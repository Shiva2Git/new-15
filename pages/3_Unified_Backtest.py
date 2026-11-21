import json
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from angelone_provider import get_historical_candles, get_nse_eq_token_map
from constant import angelone_configured
from database import (
    get_app_setting,
    get_historical_15m_candles,
    get_historical_15m_dates,
    get_historical_15m_symbols,
    set_app_setting,
    save_historical_15m_candles,
)
from fib_strategy import calculate_fib_levels, backtest_fib_reversal_sequences, normalize_candle_rows
from opening_range_strategy import backtest_opening_range_buy
from telegram_alerts import send_backtest_report

IST = ZoneInfo("Asia/Kolkata")
BATCH_SIZE = 10
STATE_PREFIX = "unified_backtest_pipeline_"

st.set_page_config(page_title="Unified Strategy Backtest", page_icon="🧪", layout="wide")
st.title("🧪 Unified Historical Backtest")
st.caption(
    "Choose one NSE trading date. One click downloads that date for the complete EQ universe, "
    "runs both strategies automatically, and sends matching setups to Telegram."
)

with st.expander("Strategy rules", expanded=False):
    st.markdown(
        """
        **Strategy 1 — Opening-range breakout**
        - 09:15 candle closes bullish.
        - 09:30 candle closes inside candle 1's range and has a lower wick.
        - 09:45 candle trades above candle 2 high.

        **Strategy 2 — Fibonacci reversal**
        - Calculate 0.50, 0.618 and 0.786 from the 09:15 opening candle.
        - Candle A does not sweep/reclaim a watched level.
        - Candle B sweeps below a Fib level and closes back above it.
        - Candle C closes above candle A high.
        - Candle D closes bullish above candle C close.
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

existing_dates = [date.fromisoformat(value) for value in get_historical_15m_dates()]
default_day = existing_dates[-1] if existing_dates else datetime.now(IST).date()

date_col, universe_col = st.columns([2, 1])
with date_col:
    selected_day = st.date_input(
        "Select one trading date",
        value=default_day,
        max_value=datetime.now(IST).date(),
        help="The selected date is the historical session downloaded and tested.",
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
completed = int(pipeline.get("next_index", 0))
total = len(pipeline.get("symbols", []))
already_downloaded = len(get_historical_15m_symbols(selected_day))

summary_col1, summary_col2, summary_col3 = st.columns(3)
summary_col1.metric("Selected date", selected_day.strftime("%d %b %Y"))
summary_col2.metric("Stocks already archived", f"{already_downloaded:,}")
summary_col3.metric("Pipeline status", status.replace("_", " ").title())

if selected_day.weekday() >= 5:
    st.warning("The selected date is a weekend. Choose an NSE trading day.")
elif selected_day == datetime.now(IST).date() and datetime.now(IST).time() < time(15, 31):
    st.warning("Today's session is not complete yet. Run the full-day historical backtest after 3:31 PM IST.")

start_disabled = (
    not universe
    or selected_day.weekday() >= 5
    or (selected_day == datetime.now(IST).date() and datetime.now(IST).time() < time(15, 31))
    or (not angelone_configured() and already_downloaded < len(universe))
)

start = st.button(
    "⬇️ Download all stocks & run both backtests",
    type="primary",
    use_container_width=True,
    disabled=start_disabled,
)

resume = False
if start:
    if not angelone_configured() and already_downloaded < len(universe):
        st.error("Configure Angel One SmartAPI credentials before downloading the selected date.")
    else:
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
        }
        save_pipeline(pipeline)
        st.rerun()

if status == "download_error":
    st.error(pipeline.get("fatal_error", "The historical download stopped unexpectedly."))
    resume = st.button("▶ Resume full-universe download", use_container_width=True)
    if resume:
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
        f"Downloading selected-day 15-minute candles: {next_index:,}/{len(symbols):,} stocks completed. "
        "The app automatically continues in small batches to respect Angel One request limits."
    )
    progress = st.progress(
        next_index / max(len(symbols), 1),
        text=f"Download progress: {next_index:,}/{len(symbols):,}",
    )
    try:
        token_map = get_nse_eq_token_map(batch)
    except Exception as exc:
        pipeline["status"] = "download_error"
        pipeline["fatal_error"] = f"Could not load Angel One instrument tokens: {str(exc)[:240]}"
        save_pipeline(pipeline)
        st.error(pipeline["fatal_error"])
        st.stop()

    downloaded = int(pipeline.get("downloaded_count", 0))
    no_candles = int(pipeline.get("no_candle_count", 0))
    errors = list(pipeline.get("errors", []))

    for offset, symbol in enumerate(batch, start=1):
        token = token_map.get(symbol)
        if not token:
            no_candles += 1
            errors.append(f"{symbol}: Angel One EQ token not found")
        else:
            try:
                raw = get_historical_candles(
                    symbol,
                    token,
                    "FIFTEEN_MINUTE",
                    f"{selected_day.isoformat()} 09:15",
                    f"{selected_day.isoformat()} 15:30",
                )
                normalized = normalize_candle_rows(raw, IST)
                normalized = [
                    row for row in normalized
                    if row["timestamp"].date() == selected_day
                    and time(9, 15) <= row["timestamp"].time().replace(tzinfo=None) < time(15, 30)
                ]
                if normalized:
                    downloaded += 1
                    save_historical_15m_candles(symbol, normalized, "Angel One SmartAPI")
                else:
                    no_candles += 1
                    errors.append(f"{symbol}: no 15-minute candles returned for {selected_day.isoformat()}")
            except Exception as exc:
                no_candles += 1
                errors.append(f"{symbol}: {str(exc)[:180]}")

        done = next_index + offset
        progress.progress(
            done / max(len(symbols), 1),
            text=f"Downloading {symbol} · {done:,}/{len(symbols):,}",
        )

    pipeline.update({
        "next_index": next_index + len(batch),
        "downloaded_count": downloaded,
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
    progress = st.progress(0, text="Running both strategies on the downloaded historical candles...")

    for index, symbol in enumerate(symbols, start=1):
        try:
            candles = get_historical_15m_candles(symbol, selected_day)
            candles = [
                candle for candle in candles
                if candle["timestamp"].astimezone(IST).date() == selected_day
                and time(9, 15) <= candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)
            ]
            if not candles:
                progress.progress(index / max(len(symbols), 1), text=f"{symbol}: no saved candles")
                continue

            opening_result = backtest_opening_range_buy(candles, 2.0)
            if opening_result:
                results.append({
                    "date": selected_day.isoformat(),
                    "symbol": symbol,
                    "company": company_by_symbol.get(symbol, symbol),
                    "strategy": "Strategy 1 · Opening Range",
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

    data_symbols = set(get_historical_15m_symbols(selected_day))
    missing_count = max(len(symbols) - len(data_symbols), 0)
    pipeline.update({
        "status": "report_pending",
        "results": results,
        "scanned_count": len(symbols),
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
        f"{len(results):,} strategy matches · "
        f"{pipeline.get('missing_count', 0):,} stocks without archived candles."
    )
    if pipeline.get("telegram_sent"):
        st.success("Telegram report sent successfully.")
    elif results:
        st.warning("Matching setups were found, but no Telegram report was sent. Check the Telegram error above or retry the report.")

    if results:
        frame = pd.DataFrame(results)
        total = len(frame)
        winners = int((frame["realized_r"] > 0).sum())
        average_return = float(frame["return_pct"].mean())
        net_r = float(frame["realized_r"].sum())
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Matching setups", f"{total:,}")
        m2.metric("Positive outcomes", f"{winners:,}")
        m3.metric("Average return", f"{average_return:.2f}%")
        m4.metric("Net R", f"{net_r:.2f}R")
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
        st.info("No stocks matched either strategy on the selected date. No Telegram report was sent.")

    errors = pipeline.get("errors", [])
    if errors:
        with st.expander(f"Download / backtest issues ({len(errors)})"):
            for error in errors:
                st.write("• " + error)

if status in {"downloading", "backtesting", "report_pending"}:
    progress_total = max(len(pipeline.get("symbols", [])), 1)
    progress_done = int(pipeline.get("next_index", 0))
    st.info(
        f"Pipeline is active for {selected_day.isoformat()}. "
        f"Download progress: {progress_done:,}/{progress_total:,}. "
        "The app continues automatically in small batches."
    )

st.warning(
    "Research limitations: all symbols are downloaded from Angel One in rate-limited batches. "
    "Historical results use 15-minute OHLC candles; when stop and target are both inside the same candle, "
    "stop is assumed first. Brokerage, taxes, spread, slippage, partial fills and intrabar sequencing are excluded. "
    "This is historical research only, not a live trading recommendation."
)
