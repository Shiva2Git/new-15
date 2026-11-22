import csv
import io
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from angelone_provider import get_historical_candles, get_nse_eq_token_map
from bullish_reversal_strategy import backtest_bullish_reversal_breakout
from fib_strategy import backtest_fib_reversal_sequences, calculate_fib_levels
from box_range_strategy import backtest_box_range_breakout
from opening_range_strategy import (
    backtest_opening_range_buy,
    is_opening_gain_eligible,
    opening_candle_gain_pct,
)

IST = ZoneInfo("Asia/Kolkata")
SOURCE = "Angel One SmartAPI"


def six_month_start(end_day=None):
    end_day = end_day or datetime.now(IST).date()
    month = end_day.month - 6
    year = end_day.year
    while month <= 0:
        month += 12
        year -= 1
    import calendar
    day = min(end_day.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def load_eq_universe():
    path = Path(__file__).resolve().parent / "nifty500.csv"
    frame = pd.read_csv(path)
    frame.columns = [str(col).strip().upper() for col in frame.columns]
    if not {"SYMBOL", "SERIES"}.issubset(frame.columns):
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns.")
    company_col = next((c for c in ("NAME OF COMPANY", "COMPANY NAME") if c in frame.columns), None)
    frame = frame.dropna(subset=["SYMBOL", "SERIES"])
    frame = frame[frame["SERIES"].astype(str).str.strip().str.upper() == "EQ"]
    companies = {}
    for _, row in frame.iterrows():
        symbol = str(row["SYMBOL"]).strip().upper()
        if symbol and symbol != "NAN":
            companies[symbol] = str(row.get(company_col, symbol)) if company_col else symbol
    return sorted(companies), companies


def get_token_map(symbols):
    return get_nse_eq_token_map(symbols)


def download_symbol_history(symbol, token, start_day, end_day):
    rows = get_historical_candles(
        symbol, token, "FIFTEEN_MINUTE",
        f"{start_day.isoformat()} 09:15",
        f"{end_day.isoformat()} 15:30",
    )
    candles = []
    for row in rows or []:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        stamp = datetime.fromisoformat(str(row[0]))
        stamp = stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp.astimezone(IST)
        if stamp.date() < start_day or stamp.date() > end_day:
            continue
        if stamp.weekday() >= 5 or stamp.time().replace(tzinfo=None) < time(9, 15) or stamp.time().replace(tzinfo=None) >= time(15, 30):
            continue
        try:
            candle = {
                "timestamp": stamp,
                "open": float(row[1]), "high": float(row[2]),
                "low": float(row[3]), "close": float(row[4]),
                "volume": int(float(row[5] or 0)),
            }
        except (TypeError, ValueError):
            continue
        candles.append(candle)
    return sorted(candles, key=lambda item: item["timestamp"])


def _signal_candles(candles, signal_time):
    return json.dumps([
        {key: float(c[key]) for key in ("open", "high", "low", "close", "volume")}
        for c in candles if c["timestamp"] <= signal_time
    ][-16:])


def backtest_symbol(symbol, company, candles):
    by_day = defaultdict(list)
    for candle in candles:
        by_day[candle["timestamp"].astimezone(IST).date()].append(candle)
    trades = []
    for day, day_candles in sorted(by_day.items()):
        if day.weekday() >= 5:
            continue
        day_candles.sort(key=lambda x: x["timestamp"])
        eligibility = next((c for c in day_candles if c["timestamp"].time().replace(tzinfo=None) == time(9, 15)), None)
        if eligibility is None or not is_opening_gain_eligible(eligibility):
            continue
        gain = opening_candle_gain_pct(eligibility)

        def append_trade(strategy, signal, entry, stop, target, exit_price, exit_time, outcome, return_pct, realized_r, **extra):
            trades.append({
                "date": day.isoformat(), "symbol": symbol, "company": company,
                "strategy": strategy, "eligibility_15m_gain_pct": round(float(gain), 4),
                "signal_time": signal.strftime("%H:%M"), "entry": float(entry),
                "stop": float(stop), "target": float(target), "exit": float(exit_price),
                "exit_time": exit_time.strftime("%H:%M"), "outcome": str(outcome),
                "return_pct": float(return_pct), "realized_r": float(realized_r),
                "signal_candles": _signal_candles(day_candles, signal), **extra,
            })

        try:
            result = backtest_opening_range_buy(day_candles, 2.0)
            if result:
                append_trade("Strategy 1 · Opening Range", result["breakout_candle_time"],
                    result["entry_price"], result["stop_price"], result["target_price"],
                    result["exit_price"], result["exit_time"], result["outcome"],
                    result["return_pct"], result["realized_r"])
        except Exception:
            pass

        try:
            result = backtest_bullish_reversal_breakout(day_candles, 2.0, day, eligibility)
            if result:
                append_trade("Strategy 3 · Price Action Reversal", result["confirmation_candle_time"],
                    result["entry_price"], result["stop_price"], result["target_price"],
                    result["exit_price"], result["exit_time"], result["outcome"],
                    result["return_pct"], result["realized_r"],
                    support_level=result.get("support_level"), rejection_low=result.get("rejection_low"),
                    breakout_level=result.get("breakout_level"), quality_score=result.get("quality_score"))
        except Exception:
            pass

        try:
            result = backtest_box_range_breakout(day_candles, 2.0)
            if result:
                append_trade("Strategy 4 · Box Range Breakout + Retest", result["signal_time"],
                    result["entry_price"], result["stop_price"], result["target_price"],
                    result["exit_price"], result["exit_time"], result["outcome"],
                    result["return_pct"], result["realized_r"],
                    box_high=result["box_high"], box_low=result["box_low"],
                    box_candles=result["box_candles"], upper_touches=result["upper_touches"],
                    lower_touches=result["lower_touches"])
        except Exception:
            pass
        try:
            opening = eligibility
            levels = calculate_fib_levels(opening["low"], opening["high"])
            results = backtest_fib_reversal_sequences(day_candles, levels, 1.0)
            if results:
                result = results[0]
                risk = float(result["entry_price"]) - float(result["stop_price"])
                realized_r = (float(result["exit_price"]) - float(result["entry_price"])) / risk if risk > 0 else 0.0
                append_trade("Strategy 2 · Fibonacci Reversal", result["candle_time"],
                    result["entry_price"], result["stop_price"], result["target_price"],
                    result["exit_price"], result["exit_time"], result["outcome"], result["return_pct"], realized_r,
                    fib_level=f'{result["fib_ratio"]:.3f} · {float(result["fib_price"]):.2f}')
        except Exception:
            pass
    return trades


def trades_to_csv(trades):
    if not trades:
        return ""
    output = io.StringIO()
    fields = list(dict.fromkeys(key for row in trades for key in row))
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(trades)
    return output.getvalue()
