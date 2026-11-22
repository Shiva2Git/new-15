import argparse
import json
import logging
import math
import time
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd

from bullish_reversal_strategy import backtest_bullish_reversal_breakout
from fib_strategy import backtest_fib_reversal_sequences, calculate_fib_levels
from box_range_strategy import backtest_box_range_breakout
from opening_range_strategy import (
    backtest_opening_range_buy,
    is_opening_gain_eligible,
    opening_candle_gain_pct,
)
from yfinance_backtest_data import (
    download_yfinance_15m_batch,
)

IST = ZoneInfo("Asia/Kolkata")
OUTPUT = ROOT / "backtest_artifacts"


def parse_trade_date(value):
    if value and value != "auto":
        return date.fromisoformat(value)
    day = datetime.now(IST).date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def load_universe():
    path = ROOT / "nifty500.csv"
    frame = pd.read_csv(path)
    frame.columns = [str(col).strip().upper() for col in frame.columns]
    if not {"SYMBOL", "SERIES"}.issubset(frame.columns):
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns")
    frame = frame.dropna(subset=["SYMBOL", "SERIES"])
    frame = frame[frame["SERIES"].astype(str).str.strip().str.upper() == "EQ"]
    symbols = sorted({
        str(value).strip().upper()
        for value in frame["SYMBOL"]
        if str(value).strip() and str(value).strip().upper() != "NAN"
    })
    return symbols


def as_ist(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def metric_rows(trades, strategy):
    rows = [row for row in trades if row["strategy"] == strategy]
    rows.sort(key=lambda row: (row["signal_time"], row["symbol"]))
    r_values = [float(row["realized_r"]) for row in rows]
    wins = sum(value > 0 for value in r_values)
    losses = sum(value < 0 for value in r_values)
    gross_profit = sum(value for value in r_values if value > 0)
    gross_loss = abs(sum(value for value in r_values if value < 0))
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for value in r_values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    return {
        "strategy": strategy,
        "trades": len(rows),
        "wins": wins,
        "losses": losses,
        "non_positive_or_flat": len(rows) - wins,
        "win_rate_pct": round(wins / len(rows) * 100, 2) if rows else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (None if gross_profit == 0 else "inf"),
        "net_r": round(sum(r_values), 3),
        "average_r": round(sum(r_values) / len(r_values), 3) if rows else 0.0,
        "max_drawdown_r": round(max_drawdown, 3),
        "average_return_pct": round(sum(float(row["return_pct"]) for row in rows) / len(rows), 3) if rows else 0.0,
        "target_hits": sum(row["outcome"] == "Target hit" for row in rows),
        "stop_hits": sum("Stop" in row["outcome"] for row in rows),
        "end_of_session": sum(row["outcome"] == "End of session" for row in rows),
    }


def record_trade(trades, symbol, company, day, strategy, eligibility_gain, signal, entry, stop, target, exit_price, exit_time, outcome, return_pct, realized_r, fib_level="—", strategy_details=None, candles=None):
    trades.append({
        "date": day.isoformat(),
        "symbol": symbol,
        "company": company,
        "strategy": strategy,
        "eligibility_15m_gain_pct": round(float(eligibility_gain), 4),
        "signal_time": as_ist(signal).strftime("%H:%M"),
        "fib_level": fib_level,
        "entry": float(entry),
        "stop": float(stop),
        "target": float(target),
        "exit": float(exit_price),
        "exit_time": as_ist(exit_time).strftime("%H:%M"),
        "outcome": str(outcome),
        "return_pct": float(return_pct),
        "realized_r": float(realized_r),
        "quality_score": (strategy_details or {}).get("quality_score"),
        "quality_max_score": (strategy_details or {}).get("quality_max_score"),
        "quality_label": (strategy_details or {}).get("quality_label"),
        "quality_factors": json.dumps((strategy_details or {}).get("quality_factors", {}), sort_keys=True),
        "relative_breakout_volume": (strategy_details or {}).get("relative_breakout_volume"),
        "support_level": (strategy_details or {}).get("support_level"),
        "rejection_low": (strategy_details or {}).get("rejection_low"),
        "structure_shift_time": (strategy_details or {}).get("structure_shift_time"),
        "breakout_level": (strategy_details or {}).get("breakout_level"),
        "retest_candle_time": (strategy_details or {}).get("retest_candle_time"),
        "signal_candles": json.dumps([{"open": float(c["open"]), "high": float(c["high"]), "low": float(c["low"]), "close": float(c["close"]), "volume": float(c.get("volume", 0) or 0)} for c in sorted((candles or []), key=lambda item: item["timestamp"]) if as_ist(c["timestamp"]) <= as_ist(signal)][-16:]),
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default="auto")
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--pause-seconds", type=float, default=2.0)
    args = parser.parse_args()

    day = parse_trade_date(args.date)
    if day.weekday() >= 5:
        raise SystemExit(f"{day} is a weekend; choose an NSE trading day")
    if day < datetime.now(IST).date() - timedelta(days=59):
        raise SystemExit("Selected date is outside Yahoo Finance's approximate 60-day intraday history window")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    symbols = load_universe()
    if not symbols:
        raise SystemExit("The EQ universe is empty")
    batch_size = max(1, min(args.batch_size, 20))
    logging.info("Starting Yahoo Finance historical backtest for %s across %d EQ symbols", day, len(symbols))

    all_15m = {}
    errors = []
    failed_15m_batches = 0

    for start in range(0, len(symbols), batch_size):
        batch = symbols[start:start + batch_size]
        logging.info("Downloading batch %d/%d: %s ...", start // batch_size + 1, math.ceil(len(symbols) / batch_size), batch[0])
        try:
            all_15m.update(download_yfinance_15m_batch(batch, day, retries=2))
        except Exception as exc:
            failed_15m_batches += 1
            errors.append({"stage": "download_15m", "symbols": ",".join(batch), "error": str(exc)[:300]})
            logging.warning("15m batch failed: %s", exc)
        if start + batch_size < len(symbols):
            time.sleep(max(0.0, args.pause_seconds))

    company_by_symbol = {}
    universe_frame = pd.read_csv(ROOT / "nifty500.csv")
    universe_frame.columns = [str(col).strip().upper() for col in universe_frame.columns]
    company_col = next((col for col in ("NAME OF COMPANY", "COMPANY NAME") if col in universe_frame.columns), None)
    if company_col:
        for _, row in universe_frame.iterrows():
            symbol = str(row.get("SYMBOL", "")).strip().upper()
            if symbol:
                company_by_symbol[symbol] = str(row.get(company_col, symbol))

    trades = []
    eligible_count = 0
    rejected_count = 0
    missing_15m = 0
    missing_opening_candle = 0
    both_data = 0

    for index, symbol in enumerate(symbols, start=1):
        candles = all_15m.get(symbol, [])
        if not candles:
            missing_15m += 1
            continue
        both_data += 1

        candles = [row for row in candles if as_ist(row["timestamp"]).date() == day]
        eligibility = next((row for row in candles if as_ist(row["timestamp"]).time().replace(tzinfo=None).isoformat(timespec="minutes") == "09:15"), None)
        if eligibility is None:
            missing_opening_candle += 1
            continue
        if not is_opening_gain_eligible(eligibility):
            rejected_count += 1
            continue

        eligible_count += 1
        gain = opening_candle_gain_pct(eligibility)
        company = company_by_symbol.get(symbol, symbol)

        try:
            result = backtest_opening_range_buy(candles, 2.0)
            if result:
                record_trade(
                    trades, symbol, company, day, "Strategy 1 · Opening Range", gain,
                    result["breakout_candle_time"], result["entry_price"], result["stop_price"],
                    result["target_price"], result["exit_price"], result["exit_time"],
                    result["outcome"], result["return_pct"], result["realized_r"], candles=candles,
                )
        except Exception as exc:
            errors.append({"stage": "strategy_1", "symbol": symbol, "error": str(exc)[:300]})

        try:
            result = backtest_bullish_reversal_breakout(candles, 2.0, day, eligibility)
            if result:
                record_trade(
                    trades, symbol, company, day, "Strategy 3 · Price Action Reversal", gain,
                    result["confirmation_candle_time"], result["entry_price"], result["stop_price"],
                    result["target_price"], result["exit_price"], result["exit_time"],
                    result["outcome"], result["return_pct"], result["realized_r"],
                    strategy_details=result, candles=candles,
                )
        except Exception as exc:
            errors.append({"stage": "strategy_3", "symbol": symbol, "error": str(exc)[:300]})

        try:
            opening = next((row for row in candles if as_ist(row["timestamp"]).time().replace(tzinfo=None).isoformat(timespec="minutes") == "09:15"), None)
            if opening:
                levels = calculate_fib_levels(opening["low"], opening["high"])
                results = backtest_fib_reversal_sequences(candles, levels, 1.0)
                if results:
                    result = results[0]
                    risk = float(result["entry_price"]) - float(result["stop_price"])
                    realized_r = (float(result["exit_price"]) - float(result["entry_price"])) / risk if risk > 0 else 0.0
                    record_trade(
                        trades, symbol, company, day, "Strategy 2 · Fibonacci Reversal", gain,
                        result["candle_time"], result["entry_price"], result["stop_price"],
                        result["target_price"], result["exit_price"], result["exit_time"],
                        result["outcome"], result["return_pct"], realized_r,
                        f'{result["fib_ratio"]:.3f} · {float(result["fib_price"]):.2f}', candles=candles,
                    )
        except Exception as exc:
            errors.append({"stage": "strategy_2", "symbol": symbol, "error": str(exc)[:300]})

        try:
            result = backtest_box_range_breakout(candles, 2.0)
            if result:
                record_trade(
                    trades, symbol, company, day, "Strategy 4 · Box Range Breakout + Retest", gain,
                    result["signal_time"], result["entry_price"], result["stop_price"],
                    result["target_price"], result["exit_price"], result["exit_time"],
                    result["outcome"], result["return_pct"], result["realized_r"],
                    strategy_details=result, candles=candles,
                )
        except Exception as exc:
            errors.append({"stage": "strategy_4", "symbol": symbol, "error": str(exc)[:300]})
        if index % 50 == 0:
            logging.info("Evaluated %d/%d symbols", index, len(symbols))

    strategy_names = [
        "Strategy 1 · Opening Range",
        "Strategy 2 · Fibonacci Reversal",
        "Strategy 3 · Bullish Reversal",
        "Strategy 4 · Box Range Breakout + Retest",
    ]
    summary = {
        "trade_date": day.isoformat(),
        "data_source": "Yahoo Finance",
        "universe_count": len(symbols),
        "downloaded_15m_symbols": len(all_15m),
        "symbols_with_15m_data": both_data,
        "eligible_3_to_9_pct": eligible_count,
        "rejected_outside_3_to_9_pct": rejected_count,
        "missing_15m_symbols": missing_15m,
        "missing_0915_15m_opening_candle": missing_opening_candle,
        "failed_15m_batches": failed_15m_batches,
        "trade_count": len(trades),
        "strategies": [metric_rows(trades, name) for name in strategy_names],
        "notes": [
            "Eligibility is exclusively the 09:15–09:30 fifteen-minute candle open-to-close gain, inclusive 3.0% to 9.0%.",
            "Strategy 1 and Strategy 3 use their production backtest functions with 2R targets.",
            "Strategy 3 replaces the previous three-candle breakout with a completed sequence: three-candle bearish structure, support rejection, bullish structure shift above the prior local swing high, then a bullish retest-and-hold close. Entry is the retest close; invalidation is the rejection low.",
            "Strategy 3 requires every core price-action stage; displacement and relative retest volume are informational quality factors only. No Fibonacci sweep is required.",
            "Strategy 2 uses its production A/B/C/D Fibonacci sequence and existing 1.0% target setting.",
            "Strategy 4 requires a 3–6 candle consolidation box with at least two upper and two lower boundary touches, a bullish close above the box, then a bullish retest that holds and closes above the box high. Entry is retest close, stop is below the retest/box boundary tolerance, and target is 2R.",
            "If stop and target are touched in the same candle, the strategy backtest assumes stop first.",
            "This is one selected-day cross-sectional backtest, not a multi-month robustness study.",
            "Fees, taxes, slippage, spread, liquidity and market impact are not included.",
            "No trading account or order execution is connected.",
        ],
    }

    OUTPUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(trades).to_csv(OUTPUT / f"trades_{day.isoformat()}.csv", index=False)
    pd.DataFrame(errors).to_csv(OUTPUT / f"errors_{day.isoformat()}.csv", index=False)
    (OUTPUT / f"summary_{day.isoformat()}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))

    if both_data == 0:
        raise SystemExit("No symbols returned 15-minute data; refusing to report an empty backtest as valid")
    if missing_opening_candle / max(both_data, 1) > 0.25:
        raise SystemExit("More than 25% of symbols with 15-minute data lack the 09:15 opening candle; coverage is insufficient")


if __name__ == "__main__":
    main()
