import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import (
    get_app_setting,
    get_historical_15m_candles,
    get_historical_15m_symbols,
    set_app_setting,
    save_historical_15m_candles,
)
from fib_strategy import calculate_fib_levels, backtest_fib_reversal_sequences
from box_range_strategy import backtest_box_range_breakout
from bullish_reversal_strategy import backtest_bullish_reversal_breakout
from opening_range_strategy import backtest_opening_range_buy, is_opening_gain_eligible, opening_candle_gain_pct
from telegram_alerts import send_backtest_report
from yfinance_backtest_data import download_yfinance_15m_batch
from global_settings import get_global_settings
from opening_candle_breakout_strategy import aggregate_to_timeframe, backtest_opening_candle_high_breakout

IST = ZoneInfo("Asia/Kolkata")
SOURCE = "Yahoo Finance"
BATCH_SIZE = 20
STATE_PREFIX = "unified_yf_backtest_pipeline_v2_"
GLOBAL_SETTINGS = get_global_settings()
STRATEGY_FLAG_KEYS = ("strategy_1_enabled", "strategy_2_enabled", "strategy_3_enabled", "strategy_4_enabled", "strategy_5_enabled")

st.set_page_config(page_title="Unified Strategy Backtest", page_icon="🧪", layout="wide")
st.title("🧪 Unified Historical Backtest")
st.caption(
    "Yahoo Finance 15-minute strategy and eligibility data. Select one trading day, download the full EQ universe, "
    "run all five strategies independently, and send matching setups to Telegram. Angel One is not used by this page."
)

with st.expander("Strategy rules", expanded=False):
    st.markdown(
        """
        **Mandatory stock-selection filter (applies to all five strategies)**
        - Only consider a stock when its 09:15–09:30 fifteen-minute candle gains 3.0% to 9.0% from its open, inclusive.
        - Gain formula: ((09:30 close − 09:15 open) / 09:15 open) × 100.
        - Stocks outside this range are excluded before all five strategies are evaluated.

        **Strategy 1 — Opening-range breakout**
        - 09:15 candle closes bullish.
        - 09:30 candle is bearish, closes inside candle 1's range, and has both upper and lower wicks.
        - The 09:30 candle body must be smaller than each wick (matching the screenshot's small-body rejection candle).
        - 09:45 candle trades above candle 2 high.

        **Strategy 2 — Fibonacci reversal**
        - Calculate 0.50, 0.618 and 0.786 from the 09:15 opening candle.
        - Candle A does not sweep/reclaim a watched level.
        - Candle B sweeps below a Fib level and closes back above it.
        - Candle C closes above candle A high.
        - Candle D closes bullish above candle C close.

        **Strategy 3 — Price-action bullish reversal**
        - Apply the same mandatory 3.0%–9.0% 09:15–09:30 fifteen-minute gain filter.
        - Require three consecutive candles with lower highs and lower lows, followed by a bullish lower-wick rejection at the local support area.
        - Require a completed bullish market-structure shift closing above the preceding three-candle local swing high.
        - Require a later bullish retest candle to trade back into the broken-level tolerance band and close above the level. A failed retest or break below the rejection low invalidates the setup.
        - Entry is the retest close; stop/invalidation is the rejection low. No Fibonacci sweep is required.
        - Displacement and relative retest volume are informational score factors, not extra mandatory filters.


        **Strategy 5 — Opening candle high breakout (15m and 1h)**
        - Use the first 09:15–09:30 15-minute candle to define its high and low; monitor subsequent completed 15-minute candles independently.
        - Use the first 09:15–10:15 one-hour candle to define its high and low; only start evaluating one-hour breakouts after 10:15.
        - A BUY signal requires a subsequent completed candle to close strictly above that timeframe’s opening high. A wick/touch above the level is not enough.
        - Entry reference is the breakout candle close; stop reference is the opening candle low.

        **Strategy 4 — Box Range breakout + retest**
        - After the mandatory opening-candle filter, identify a 3–6 candle consolidation box.
        - Require at least two touches near both the box high and box low.
        - Require a bullish candle to close above the box high.
        - Wait for a later bullish candle to retest the box-high tolerance band and close back above the box high.
        - Entry is the retest close; stop is below the retest/box boundary tolerance; target is 2R.
        - A breakout without a confirmed retest does not trigger a BUY alert.
        """
    )

csv_path = Path(__file__).resolve().parents[1] / "nifty500.csv"
universe = []
company_by_symbol = {}
try:
    universe_frame = pd.read_csv(csv_path)
    universe_frame.columns = [str(column).strip().upper() for column in universe_frame.columns]
    if not {"SYMBOL", "SERIES"}.issubset(universe_frame.columns):
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns.")
    company_column = next(
        (column for column in ("NAME OF COMPANY", "COMPANY NAME") if column in universe_frame.columns),
        None,
    )
    universe_frame = universe_frame.dropna(subset=["SYMBOL", "SERIES"])
    universe_frame = universe_frame[
        universe_frame["SERIES"].astype(str).str.strip().str.upper() == "EQ"
    ]
    for _, item in universe_frame.iterrows():
        symbol = str(item["SYMBOL"]).strip().upper()
        if not symbol or symbol == "NAN":
            continue
        company_by_symbol[symbol] = (
            str(item[company_column]).strip()
            if company_column and pd.notna(item[company_column]) else symbol
        )
    universe = sorted(company_by_symbol)
except Exception as exc:
    st.error(f"Could not load the EQ stock universe: {exc}")

now = datetime.now(IST)
oldest_day = now.date() - timedelta(days=59)
default_backtest_day = now.date() - timedelta(days=1)
while default_backtest_day.weekday() >= 5:
    default_backtest_day -= timedelta(days=1)
date_col, universe_col = st.columns([2, 1])
with date_col:
    selected_day = st.date_input(
        "Select one trading date",
        value=max(oldest_day, default_backtest_day),
        min_value=oldest_day,
        max_value=now.date(),
        help="Yahoo Finance 15-minute history is generally available for only the latest 60 days.",
    )
with universe_col:
    st.metric("EQ stocks in universe", f"{len(universe):,}")

state_key = STATE_PREFIX + selected_day.isoformat()


def load_pipeline():
    try:
        raw = get_app_setting(state_key, "{}")
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def save_pipeline(value):
    set_app_setting(state_key, json.dumps(value, ensure_ascii=False))


pipeline = load_pipeline()
status = pipeline.get("status", "idle")
already_downloaded = len(get_historical_15m_symbols(selected_day, SOURCE))

summary_col1, summary_col2, summary_col3 = st.columns(3)
summary_col1.metric("Selected date", selected_day.strftime("%d %b %Y"))
summary_col2.metric("Yahoo stocks archived", f"{already_downloaded:,}")
summary_col3.metric("Pipeline status", status.replace("_", " ").title())

if selected_day.weekday() >= 5:
    st.warning("The selected date is a weekend. Choose an NSE trading day.")
elif selected_day == now.date() and now.time() < time(15, 31):
    st.warning("Today's session is not complete yet. Run the full-day historical backtest after 3:31 PM IST.")

start_disabled = (
    not universe
    or selected_day.weekday() >= 5
    or (selected_day == now.date() and now.time() < time(15, 31))
    or status in {"downloading", "backtesting", "report_pending"}
)

start = st.button(
    "⬇️ Download all EQ stocks & run enabled strategies",
    type="primary",
    use_container_width=True,
    disabled=start_disabled,
)

if start:
    pipeline = {
        "status": "downloading",
        "symbols": universe,
        "next_index": 0,
        "downloaded_count": 0,
        "no_candle_count": 0,
        "errors": [],
        "results": [],
        "selected_day": selected_day.isoformat(),
        "universe_count": len(universe),
        "data_source": SOURCE,
        "strategy_flags": {key: GLOBAL_SETTINGS[key] for key in STRATEGY_FLAG_KEYS},
    }
    save_pipeline(pipeline)
    st.rerun()

if status == "download_error":
    st.error(pipeline.get("fatal_error", "The Yahoo Finance download stopped unexpectedly."))
    if st.button("▶ Resume full-universe download", use_container_width=True):
        pipeline["status"] = "downloading"
        pipeline.pop("fatal_error", None)
        save_pipeline(pipeline)
        st.rerun()

pipeline = load_pipeline()
status = pipeline.get("status", "idle")

if status == "downloading":
    symbols = pipeline.get("symbols", [])
    next_index = int(pipeline.get("next_index", 0))
    batch = symbols[next_index:next_index + BATCH_SIZE]
    if not batch:
        pipeline["status"] = "backtesting"
        save_pipeline(pipeline)
        st.rerun()

    st.info(
        f"Downloading Yahoo Finance 15-minute candles: {next_index:,}/{len(symbols):,} stocks completed. "
        "The app continues in batches of 20."
    )
    progress = st.progress(
        next_index / max(len(symbols), 1),
        text=f"Yahoo Finance download: {next_index:,}/{len(symbols):,}",
    )
    try:
        downloaded = download_yfinance_15m_batch(batch, selected_day)
    except Exception as exc:
        pipeline["status"] = "download_error"
        pipeline["fatal_error"] = f"Yahoo Finance batch failed: {str(exc)[:240]}"
        save_pipeline(pipeline)
        st.error(pipeline["fatal_error"])
        st.stop()

    no_candles = int(pipeline.get("no_candle_count", 0))
    errors = list(pipeline.get("errors", []))
    saved_symbols = 0
    for offset, symbol in enumerate(batch, start=1):
        candles = downloaded.get(symbol, [])
        if candles:
            save_historical_15m_candles(symbol, candles, SOURCE)
            saved_symbols += 1
        else:
            no_candles += 1
            errors.append(f"{symbol}: Yahoo Finance returned no valid 15-minute candles.")
        done = next_index + offset
        progress.progress(
            done / max(len(symbols), 1),
            text=f"Downloaded {symbol} · {done:,}/{len(symbols):,}",
        )

    pipeline.update({
        "next_index": next_index + len(batch),
        "downloaded_count": int(pipeline.get("downloaded_count", 0)) + saved_symbols,
        "no_candle_count": no_candles,
        "errors": errors[-1000:],
    })
    if pipeline["next_index"] >= len(symbols):
        pipeline["status"] = "backtesting"
    save_pipeline(pipeline)
    st.rerun()

if status == "backtesting":
    symbols = pipeline.get("symbols", universe)
    results = []
    errors = list(pipeline.get("errors", []))
    eligible_count = 0
    opening_filter_rejected = 0
    missing_opening_candle_count = 0
    strategy_flags = pipeline.get("strategy_flags") or {key: True for key in STRATEGY_FLAG_KEYS}
    progress = st.progress(0, text="Applying the opening filter, then running enabled strategies...")

    for index, symbol in enumerate(symbols, start=1):
        try:
            candles = get_historical_15m_candles(symbol, selected_day, SOURCE)
            candles = [
                candle for candle in candles
                if candle["timestamp"].astimezone(IST).date() == selected_day
                and time(9, 15) <= candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)
            ]
            if not candles:
                progress.progress(index / max(len(symbols), 1), text=f"{symbol}: no Yahoo candles")
                continue

            eligibility_candle = next(
                (c for c in candles
                 if c["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)),
                None,
            )
            if eligibility_candle is None:
                missing_opening_candle_count += 1
                progress.progress(index / max(len(symbols), 1), text=f"{symbol}: missing 09:15 15-minute opening candle")
                continue
            if not is_opening_gain_eligible(eligibility_candle):
                opening_filter_rejected += 1
                progress.progress(index / max(len(symbols), 1), text=f"{symbol}: excluded by 09:15–09:30 3%–9% filter")
                continue
            eligible_count += 1
            first_candle_gain = opening_candle_gain_pct(eligibility_candle)

            if strategy_flags.get("strategy_1_enabled", True):
                opening_result = backtest_opening_range_buy(candles, 2.0)
                if opening_result:
                    results.append({
                        "date": selected_day.isoformat(),
                        "symbol": symbol,
                        "company": company_by_symbol.get(symbol, symbol),
                        "strategy": "Strategy 1 · Opening Range",
                        "eligibility_15m_gain_pct": first_candle_gain,
                        "signal_time": opening_result["breakout_candle_time"].strftime("%H:%M"),
                        "fib_level": "—",
                        "entry": float(opening_result["entry_price"]),
                        "stop": float(opening_result["stop_price"]),
                        "target": float(opening_result["target_price"]),
                        "exit": float(opening_result["exit_price"]),
                        "exit_time": opening_result["exit_time"].strftime("%H:%M"),
                        "outcome": opening_result["outcome"],
                        "return_pct": float(opening_result["return_pct"]),
                        "realized_r": float(opening_result["realized_r"]),
                    })


            opening = next(
                (
                    candle for candle in candles
                    if candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)
                ),
                None,
            )
            if strategy_flags.get("strategy_3_enabled", True):
                reversal_result = backtest_bullish_reversal_breakout(candles, 2.0, selected_day, eligibility_candle)
                if reversal_result:
                    results.append({
                        "date": selected_day.isoformat(),
                        "symbol": symbol,
                        "company": company_by_symbol.get(symbol, symbol),
                        "strategy": "Strategy 3 · Price Action Reversal",
                        "eligibility_15m_gain_pct": first_candle_gain,
                        "signal_time": reversal_result["confirmation_candle_time"].strftime("%H:%M"),
                        "fib_level": "No Fib sweep required",
                        "entry": float(reversal_result["entry_price"]),
                        "stop": float(reversal_result["stop_price"]),
                        "target": float(reversal_result["target_price"]),
                        "exit": float(reversal_result["exit_price"]),
                        "exit_time": reversal_result["exit_time"].strftime("%H:%M"),
                        "outcome": reversal_result["outcome"],
                        "return_pct": float(reversal_result["return_pct"]),
                        "realized_r": float(reversal_result["realized_r"]),
                        "support_level": float(reversal_result["support_level"]),
                        "rejection_low": float(reversal_result["rejection_low"]),
                        "structure_shift_time": reversal_result["structure_shift_time"].strftime("%H:%M"),
                        "breakout_level": float(reversal_result["breakout_level"]),
                        "retest_time": reversal_result["retest_candle_time"].strftime("%H:%M"),
                        "quality_score": str(reversal_result["quality_score"]) + "/" + str(reversal_result["quality_max_score"]),
                        "quality_label": reversal_result["quality_label"],
                    })


            if strategy_flags.get("strategy_5_enabled", True):
                for timeframe_minutes in (15, 60):
                    breakout_rows = candles if timeframe_minutes == 15 else aggregate_to_timeframe(candles, 60)
                    breakout_result = backtest_opening_candle_high_breakout(breakout_rows, timeframe_minutes, 2.0, selected_day)
                    if breakout_result:
                        timeframe_label = "15m" if timeframe_minutes == 15 else "1h"
                        results.append({
                            "date": selected_day.isoformat(),
                            "symbol": symbol,
                            "company": company_by_symbol.get(symbol, symbol),
                            "strategy": f"Strategy 5 · {timeframe_label} Opening High Breakout",
                            "eligibility_15m_gain_pct": first_candle_gain,
                            "signal_time": breakout_result["breakout_candle_time"].strftime("%H:%M"),
                            "fib_level": f"Opening high ₹{breakout_result['opening_high']:.2f} / low ₹{breakout_result['opening_low']:.2f}",
                            "entry": float(breakout_result["entry_price"]),
                            "stop": float(breakout_result["stop_price"]),
                            "target": float(breakout_result["target_price"]),
                            "exit": float(breakout_result["exit_price"]),
                            "exit_time": breakout_result["exit_time"].strftime("%H:%M"),
                            "outcome": breakout_result["outcome"],
                            "return_pct": float(breakout_result["return_pct"]),
                            "realized_r": float(breakout_result["realized_r"]),
                        })

            if strategy_flags.get("strategy_4_enabled", True):
                box_result = backtest_box_range_breakout(candles, 2.0)
                if box_result:
                    results.append({
                        "date": selected_day.isoformat(),
                        "symbol": symbol,
                        "company": company_by_symbol.get(symbol, symbol),
                        "strategy": "Strategy 4 · Box Range Breakout + Retest",
                        "eligibility_15m_gain_pct": first_candle_gain,
                        "signal_time": box_result["signal_time"].strftime("%H:%M"),
                        "fib_level": f"Box ₹{box_result['box_low']:.2f}–₹{box_result['box_high']:.2f}",
                        "entry": float(box_result["entry_price"]),
                        "stop": float(box_result["stop_price"]),
                        "target": float(box_result["target_price"]),
                        "exit": float(box_result["exit_price"]),
                        "exit_time": box_result["exit_time"].strftime("%H:%M"),
                        "outcome": box_result["outcome"],
                        "return_pct": float(box_result["return_pct"]),
                        "realized_r": float(box_result["realized_r"]),
                        "box_candles": int(box_result["box_candles"]),
                        "upper_touches": int(box_result["upper_touches"]),
                        "lower_touches": int(box_result["lower_touches"]),
                    })

            if opening and strategy_flags.get("strategy_2_enabled", True):
                if opening:
                    fib_levels = calculate_fib_levels(opening["low"], opening["high"])
                    fib_results = backtest_fib_reversal_sequences(candles, fib_levels, 1.0)
                    if fib_results:
                        fib_result = fib_results[0]
                        risk = float(fib_result["entry_price"]) - float(fib_result["stop_price"])
                        results.append({
                            "date": selected_day.isoformat(),
                            "symbol": symbol,
                            "company": company_by_symbol.get(symbol, symbol),
                            "strategy": "Strategy 2 · Fibonacci Reversal",
                            "eligibility_15m_gain_pct": first_candle_gain,
                            "signal_time": fib_result["candle_time"].strftime("%H:%M"),
                            "fib_level": f"{fib_result['fib_ratio']:.3f} · ₹{fib_result['fib_price']:.2f}",
                            "entry": float(fib_result["entry_price"]),
                            "stop": float(fib_result["stop_price"]),
                            "target": float(fib_result["target_price"]),
                            "exit": float(fib_result["exit_price"]),
                            "exit_time": fib_result["exit_time"].strftime("%H:%M"),
                            "outcome": fib_result["outcome"],
                            "return_pct": float(fib_result["return_pct"]),
                            "realized_r": (float(fib_result["exit_price"]) - float(fib_result["entry_price"])) / risk if risk > 0 else 0.0,
                        })

        except Exception as exc:
            errors.append(f"{symbol}: backtest error: {str(exc)[:180]}")
        progress.progress(index / max(len(symbols), 1), text=f"Backtesting {symbol} · {index:,}/{len(symbols):,}")

    data_symbols = set(get_historical_15m_symbols(selected_day, SOURCE))
    missing_15m_count = len(set(symbols) - data_symbols)
    missing_count = missing_15m_count
    pipeline.update({
        "status": "report_pending",
        "results": results,
        "scanned_count": len(symbols),
        "eligible_count": eligible_count,
        "opening_filter_rejected": opening_filter_rejected,
        "missing_15m_count": missing_15m_count,
        "missing_opening_candle_count": missing_opening_candle_count,
        "missing_count": missing_count,
        "errors": errors[-1000:],
    })
    save_pipeline(pipeline)
    st.rerun()

if status == "report_pending":
    results = pipeline.get("results", [])
    try:
        if results:
            send_backtest_report(
                selected_day.isoformat(),
                results,
                int(pipeline.get("scanned_count", len(universe))),
                int(pipeline.get("missing_count", 0)),
                pipeline.get("errors", []),
            )
            pipeline["telegram_sent"] = True
        else:
            pipeline["telegram_sent"] = False
        pipeline["status"] = "completed"
        save_pipeline(pipeline)
        st.rerun()
    except Exception as exc:
        pipeline["status"] = "report_error"
        pipeline["telegram_error"] = str(exc)[:240]
        save_pipeline(pipeline)
        st.rerun()

if status == "report_error":
    st.error(f"Backtest finished, but Telegram report delivery failed: {pipeline.get('telegram_error', 'Unknown Telegram error')}")
    if st.button("📨 Retry Telegram report", use_container_width=True):
        pipeline["status"] = "report_pending"
        save_pipeline(pipeline)
        st.rerun()

pipeline = load_pipeline()
status = pipeline.get("status", "idle")
if status == "completed":
    results = pipeline.get("results", [])
    st.success(
        f"Backtest completed for {selected_day.isoformat()}: "
        f"{pipeline.get('scanned_count', 0):,} EQ stocks scanned · "
        f"{pipeline.get('eligible_count', 0):,} passed the 09:15–09:30 fifteen-minute 3%–9% filter · "
        f"{len(results):,} strategy matches · "
        f"{pipeline.get('missing_count', 0):,} stocks missing 15-minute Yahoo data."
    )
    if pipeline.get("telegram_sent"):
        st.success("Telegram report sent successfully.")
    elif results:
        st.warning("Matching setups were found, but no Telegram report was sent. Retry the report if needed.")

    if results:
        frame = pd.DataFrame(results)
        total = len(frame)
        winners = int((frame["realized_r"] > 0).sum())
        average_return = float(frame["return_pct"].mean())
        net_r = float(frame["realized_r"].sum())
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Matching setups", f"{total:,}")
        st.caption(
            f"09:15–09:30 fifteen-minute gain filter: {pipeline.get('eligible_count', 0):,} eligible · "
            f"{pipeline.get('opening_filter_rejected', 0):,} rejected. "
            "Gain is measured from the 09:15 open to the 09:30 close."
        )
        m2.metric("Positive outcomes", f"{winners:,}")
        m3.metric("Average return", f"{average_return:.2f}%")
        m4.metric("Net R", f"{net_r:.2f}R")
        st.caption(
            f"Missing 09:15 opening candles: {pipeline.get('missing_opening_candle_count', 0):,} · "
            f"Missing 15-minute symbols: {pipeline.get('missing_15m_count', 0):,}"
        )
        st.dataframe(
            frame.sort_values(["strategy", "symbol"]),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "⬇️ Download selected-day results CSV",
            frame.to_csv(index=False).encode("utf-8"),
            f"strategy_backtest_{selected_day.isoformat()}.csv",
            "text/csv",
        )
    else:
        st.info("No stocks matched the enabled strategies. No Telegram message was sent.")

    errors = pipeline.get("errors", [])
    if errors:
        with st.expander(f"Download / backtest issues ({len(errors)})"):
            for error in errors:
                st.write("• " + error)

if status in {"downloading", "backtesting", "report_pending"}:
    progress_total = max(len(pipeline.get("symbols", [])), 1)
    progress_done = int(pipeline.get("next_index", 0))
    st.info(
        f"Pipeline active for {selected_day.isoformat()}. "
        f"Download progress: {progress_done:,}/{progress_total:,}."
    )

st.warning(
    "Yahoo Finance intraday history is limited to approximately 60 days and may omit or throttle symbols. "
    "Only rows saved with source=Yahoo Finance are used in this backtest. When stop and target are both "
    "inside the same candle, stop is assumed first. Brokerage, taxes, spread, slippage and partial fills "
    "are excluded. Historical research only; no orders are placed."
)
