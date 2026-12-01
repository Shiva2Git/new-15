import json
import time as clock
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import get_historical_15m_candles, get_historical_15m_symbols, save_historical_15m_candles, get_historical_5m_candles, get_historical_5m_symbols, save_historical_5m_candles, get_historical_1h_candles, get_historical_1h_symbols, save_historical_1h_candles, get_historical_1h_context_symbols
from yfinance_backtest_data import download_yfinance_15m_batch, download_yfinance_5m_batch, download_yfinance_1h_batch
from opening_range_strategy import detect_opening_range_buy, is_opening_gain_eligible, opening_candle_gain_pct
from bullish_reversal_strategy import detect_bullish_reversal_breakout
from fib_strategy import calculate_fib_levels, detect_fib_reversal_sequences
from box_range_strategy import detect_box_range_breakout
from opening_candle_breakout_strategy import detect_opening_candle_high_breakout
from telegram_alerts import send_market_replay_buy_alert
from stock_chart import build_stock_chart
from reversal_ai import analyze_replay_reversal_candidates, get_active_reversal_provider
from ai_request_manager import get_ai_queue_status
from oxion_replay import build_replay_timeframe_payload, validate_replay_candidate
from multi_timeframe import get_timeframe_readiness
from global_settings import get_global_settings, TIMEFRAME_MINUTES

IST = ZoneInfo("Asia/Kolkata")
SOURCE = "Yahoo Finance"
BATCH_SIZE = 20
MIN_REPLAY_PRICE = 100.0
MAX_REPLAY_PRICE = 3000.0
GLOBAL_SETTINGS = get_global_settings()
ANALYSIS_TIMEFRAME = GLOBAL_SETTINGS["timeframe"]
ANALYSIS_MINUTES = GLOBAL_SETTINGS["timeframe_minutes"]


@st.cache_resource
def _replay_ai_executor():
    return ThreadPoolExecutor(max_workers=1)


@st.cache_resource
def _replay_ai_state_lock():
    import threading
    return threading.Lock()
st.set_page_config(page_title="Market Replay", page_icon="⏪", layout="wide")
st.title("⏪ Historical Market Replay")
st.caption(f"Recreate a historical NSE session using the global {ANALYSIS_TIMEFRAME} opening filter. Strategy 5 uses a completed 5-minute close above the first 15-minute candle close; its separate 1-hour setup continues to use the first 1-hour candle high. Historical replay is sandbox-only and never places broker orders.")

universe_path = __import__("pathlib").Path(__file__).resolve().parents[1] / "nifty500.csv"
universe = []
company_by_symbol = {}
try:
    universe_frame = pd.read_csv(universe_path)
    universe_frame.columns = [str(column).strip().upper() for column in universe_frame.columns]
    if not {"SYMBOL", "SERIES"}.issubset(universe_frame.columns):
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns.")
    company_column = next((name for name in ("NAME OF COMPANY", "COMPANY NAME") if name in universe_frame.columns), None)
    universe_frame = universe_frame.dropna(subset=["SYMBOL", "SERIES"])
    universe_frame = universe_frame[universe_frame["SERIES"].astype(str).str.strip().str.upper() == "EQ"]
    for _, item in universe_frame.iterrows():
        symbol = str(item["SYMBOL"]).strip().upper()
        if symbol and symbol != "NAN":
            company_by_symbol[symbol] = str(item[company_column]).strip() if company_column and pd.notna(item[company_column]) else symbol
    universe = sorted(company_by_symbol)
except Exception as exc:
    st.error(f"Could not load the EQ universe: {exc}")

now = datetime.now(IST)
oldest_day = now.date() - timedelta(days=59)
default_day = now.date() - timedelta(days=1)
while default_day.weekday() >= 5:
    default_day -= timedelta(days=1)

date_col, count_col = st.columns([2, 1])
with date_col:
    selected_day = st.date_input(
        "Historical NSE trading date",
        value=max(oldest_day, default_day),
        min_value=oldest_day,
        max_value=now.date(),
        help="Yahoo Finance 15-minute intraday history is generally limited to approximately 60 days.",
        key="market_replay_date",
    )
with count_col:
    st.metric("EQ universe", f"{len(universe):,}")

if selected_day.weekday() >= 5:
    st.warning("The selected date is a weekend. Choose a historical NSE trading day.")
if selected_day == now.date() and now.time() < time(15, 31):
    st.warning("Today's session is not complete. Select a completed historical trading day.")

st.markdown("### 1. Sandbox safety")
test_mode = st.toggle(
    "TEST MODE — historical replay only",
    value=True,
    key="market_replay_test_mode",
    help="This page is permanently alert-only. TEST MODE must remain enabled. No broker connection or order function is used.",
)
if not test_mode:
    st.error("Market Replay is locked. Turn TEST MODE on to continue. This page cannot place real or virtual orders.")

cached_symbols = set(get_historical_15m_symbols(selected_day, SOURCE))
cached_5m_symbols = set(get_historical_5m_symbols(selected_day, SOURCE))
cached_1h_symbols = set(get_historical_1h_symbols(selected_day, SOURCE))
cached_1h_context_symbols = set(get_historical_1h_context_symbols(24, SOURCE, selected_day))
missing_symbols = [symbol for symbol in universe if symbol not in cached_symbols or symbol not in cached_5m_symbols or symbol not in cached_1h_symbols or symbol not in cached_1h_context_symbols]
data_col1, data_col2, data_col3 = st.columns(3)
data_col1.metric("Symbols with 15M archive", f"{len(cached_symbols):,}")
data_col2.metric("Symbols missing 1H / 15M / 5M", f"{len(missing_symbols):,}")
data_col3.metric("Data source", SOURCE)

download_key = "market_replay_download_state"
if st.button(
    "⬇️ Prepare historical data for all EQ stocks",
    type="primary",
    width="stretch",
    disabled=(not test_mode or selected_day.weekday() >= 5 or (selected_day == now.date() and now.time() < time(15, 31)) or not universe),
):
    st.session_state[download_key] = {
        "status": "downloading",
        "symbols": missing_symbols,
        "next_index": 0,
        "downloaded": 0,
        "empty": 0,
        "errors": [],
        "date": selected_day.isoformat(),
    }
    if not missing_symbols:
        st.session_state[download_key]["status"] = "completed"
    st.rerun()

download_state = st.session_state.get(download_key, {})
if download_state.get("date") == selected_day.isoformat() and download_state.get("status") == "downloading":
    symbols = download_state.get("symbols", [])
    start_index = int(download_state.get("next_index", 0))
    batch = symbols[start_index:start_index + BATCH_SIZE]
    if batch:
        progress = st.progress(start_index / max(len(symbols), 1), text=f"Downloading historical 1H + 15M + 5M data: {start_index}/{len(symbols)}")
        try:
            downloaded = download_yfinance_15m_batch(batch, selected_day)
            for symbol in batch:
                rows = downloaded.get(symbol, [])
                if rows:
                    save_historical_15m_candles(symbol, rows, SOURCE)
            downloaded_5m = download_yfinance_5m_batch(batch, selected_day)
            downloaded_1h = download_yfinance_1h_batch(batch, selected_day)
            for symbol in batch:
                rows = downloaded.get(symbol, [])
                rows_5m = downloaded_5m.get(symbol, [])
                rows_1h = downloaded_1h.get(symbol, [])
                if rows_5m:
                    save_historical_5m_candles(symbol, rows_5m, SOURCE)
                if rows_1h:
                    save_historical_1h_candles(symbol, rows_1h, SOURCE)
                if rows and rows_5m and rows_1h:
                    download_state["downloaded"] += 1
                else:
                    download_state["empty"] += 1
                    missing = []
                    if not rows:
                        missing.append("15M")
                    if not rows_5m:
                        missing.append("5M")
                    if not rows_1h:
                        missing.append("1H")
                    download_state["errors"].append(f"{symbol}: no Yahoo Finance {'/'.join(missing)} candles")
            download_state["next_index"] = start_index + len(batch)
            if download_state["next_index"] >= len(symbols):
                download_state["status"] = "completed"
        except Exception as exc:
            download_state["status"] = "download_error"
            download_state["fatal_error"] = str(exc)[:300]
        st.session_state[download_key] = download_state
        st.rerun()
    else:
        download_state["status"] = "completed"
        st.session_state[download_key] = download_state
        st.rerun()

if download_state.get("date") == selected_day.isoformat():
    if download_state.get("status") == "download_error":
        st.error("Historical download stopped: " + download_state.get("fatal_error", "Unknown error"))
        if st.button("Resume historical download"):
            download_state["status"] = "downloading"
            download_state.pop("fatal_error", None)
            st.session_state[download_key] = download_state
            st.rerun()
    elif download_state.get("status") == "completed":
        st.success(
            f"Historical data ready. Downloaded {download_state.get('downloaded', 0)} symbols; "
            f"{download_state.get('empty', 0)} returned no candles."
        )
    elif download_state.get("status") == "downloading":
        st.info(f"Historical download progress: {download_state.get('next_index', 0)}/{len(download_state.get('symbols', []))} symbols.")

st.markdown("### 2. Start the historical market")
replay_available_symbols = sorted(get_historical_15m_symbols(selected_day, SOURCE))
selected_replay_symbols = st.multiselect(
    "Optional manual stock selection",
    options=replay_available_symbols,
    default=[],
    key=f"market_replay_selected_symbols_{selected_day.isoformat()}",
    help="Select one or more stocks to replay only those symbols. Leave this empty to test every archived EQ stock that passes the global timeframe, gain, price and minimum-volume filters.",
)
st.caption(f"No stocks selected = automatically test all archived stocks that pass the global {ANALYSIS_TIMEFRAME} and gain settings.")
speed_col, start_col = st.columns([1, 2])
with speed_col:
    min_opening_volume = st.number_input(
        f"Minimum {ANALYSIS_TIMEFRAME} candle volume (shares)",
        min_value=0,
        max_value=100000000,
        value=10000,
        step=1000,
        key="market_replay_min_opening_volume",
        help="Stocks below this first selected-timeframe candle volume are excluded before strategy and AI analysis.",
    )
    seconds_per_candle = st.selectbox(
        "Replay speed",
        options=[30, 10, 5, 1],
        format_func=lambda value: f"{value} second{'s' if value != 1 else ''} per {ANALYSIS_TIMEFRAME} candle",
        index=0,
        key="market_replay_speed",
    )
    enable_oxion = st.checkbox(
        "Enable global AI reversal analysis",
        value=True,
        key="market_replay_oxion_enabled",
        help="Analyzes only stocks that passed the global opening timeframe and gain filter, using candles visible at the simulated replay time.",
    )
with start_col:
    st.write("")
    st.write("")
    start_market = st.button(
        "▶️ START MARKET",
        type="primary",
        width="stretch",
        disabled=(
            not test_mode
            or selected_day.weekday() >= 5
            or (selected_day == now.date() and now.time() < time(15, 31))
            or not get_historical_15m_symbols(selected_day, SOURCE)
            or not get_historical_5m_symbols(selected_day, SOURCE)
            or not get_historical_1h_symbols(selected_day, SOURCE)
            or download_state.get("status") == "downloading"
        ),
    )

if start_market:
    available_symbols = get_historical_15m_symbols(selected_day, SOURCE)
    symbols = [symbol for symbol in available_symbols if not selected_replay_symbols or symbol in selected_replay_symbols]
    candles_by_symbol = {}
    candles_15m_by_symbol = {}
    timeline = set()
    candles_5m_by_symbol = {}
    candles_1h_by_symbol = {}
    for symbol in symbols:
        rows_15m = get_historical_15m_candles(symbol, selected_day, SOURCE)
        rows_5m = get_historical_5m_candles(symbol, selected_day, SOURCE)
        if ANALYSIS_TIMEFRAME == "5m":
            rows = rows_5m
        elif ANALYSIS_TIMEFRAME == "1h":
            rows = get_historical_1h_candles(symbol, selected_day, SOURCE)
        else:
            rows = rows_15m
        rows_1h = get_historical_1h_candles(symbol, None, SOURCE)
        rows_5m = [
            row for row in rows_5m
            if row["timestamp"].astimezone(IST).date() == selected_day
            and time(9, 15) <= row["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)
        ]
        if rows_5m:
            candles_5m_by_symbol[symbol] = rows_5m
            timeline.update(row["timestamp"] + timedelta(minutes=5) for row in rows_5m)
        if rows_1h:
            candles_1h_by_symbol[symbol] = rows_1h
            timeline.update(row["timestamp"] + timedelta(minutes=60) for row in rows_1h if row["timestamp"].astimezone(IST).date() == selected_day)
        if rows_15m:
            timeline.update(row["timestamp"] + timedelta(minutes=15) for row in rows_15m if row["timestamp"].astimezone(IST).date() == selected_day)
        session_close = datetime.combine(selected_day, time(15, 30), tzinfo=IST)
        rows = [
            row for row in rows
            if row["timestamp"].astimezone(IST).date() == selected_day
            and time(9, 15) <= row["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)
            and row["timestamp"].astimezone(IST) + timedelta(minutes=ANALYSIS_MINUTES) <= session_close
        ]
        rows_15m = [row for row in rows_15m if row["timestamp"].astimezone(IST).date() == selected_day and time(9, 15) <= row["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)]
        if rows_15m:
            candles_15m_by_symbol[symbol] = rows_15m
        rows = [row for row in rows if row["timestamp"].astimezone(IST).date() == selected_day and time(9, 15) <= row["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)]
        if rows:
            candles_by_symbol[symbol] = rows
            timeline.update(row["timestamp"] for row in rows)
    timestamps = sorted(timeline)
    if not timestamps:
        st.error(f"No {ANALYSIS_TIMEFRAME} candles are archived for this date. Prepare the historical data first.")
    else:
        st.session_state["market_replay_state"] = {
            "date": selected_day.isoformat(),
            "status": "running",
            "index": -1,
            "timestamps": timestamps,
            "candles_by_symbol": candles_by_symbol,
            "candles_15m_by_symbol": candles_15m_by_symbol,
            "analysis_timeframe": ANALYSIS_TIMEFRAME,
            "analysis_timeframe_minutes": ANALYSIS_MINUTES,
            "min_gain_pct": GLOBAL_SETTINGS["min_gain_pct"],
            "max_gain_pct": GLOBAL_SETTINGS["max_gain_pct"],
            "gain_mode": GLOBAL_SETTINGS["gain_mode"],
            "strategy_1_enabled": GLOBAL_SETTINGS["strategy_1_enabled"],
            "strategy_2_enabled": GLOBAL_SETTINGS["strategy_2_enabled"],
            "strategy_3_enabled": GLOBAL_SETTINGS["strategy_3_enabled"],
            "strategy_4_enabled": GLOBAL_SETTINGS["strategy_4_enabled"],
            "strategy_5_enabled": GLOBAL_SETTINGS.get("strategy_5_enabled", True),
            "candles_5m_by_symbol": candles_5m_by_symbol,
            "candles_1h_by_symbol": candles_1h_by_symbol,
            "symbols": sorted(candles_by_symbol),
            "seconds_per_candle": int(seconds_per_candle),
            "min_opening_volume": int(min_opening_volume),
            "min_price": MIN_REPLAY_PRICE,
            "max_price": MAX_REPLAY_PRICE,
            "manually_selected_symbols": list(selected_replay_symbols),
            "last_tick": clock.monotonic(),
            "alerts": [],
            "sent_keys": [],
            "eligible_symbols": [],
            "excluded_symbols": [],
            "eligibility_checked": [],
            "errors": [],
            "oxion_enabled": bool(enable_oxion),
            "oxion_analyzed_timestamps": [],
            "oxion_pending": [],
            "oxion_results": [],
            "oxion_readiness": {},
            "oxion_readiness_finalized": False,
        }
        st.rerun()

def _send_replay_signal(state, symbol, strategy, signal_time, entry, stop, details):
    key = f"{symbol}|{strategy}|{signal_time.isoformat()}"
    if key in state["sent_keys"]:
        return
    state["sent_keys"].append(key)
    risk = float(entry) - float(stop)
    target = float(entry) + 2.0 * risk if risk > 0 else float(entry)
    alert = {
        "symbol": symbol,
        "company": company_by_symbol.get(symbol, symbol),
        "strategy": strategy,
        "trade_date": state["date"],
        "signal_time": signal_time.astimezone(IST).strftime("%H:%M"),
        "entry": float(entry),
        "stop": float(stop),
        "target": float(target),
        "details": details,
    }
    if strategy == "AI · Historical Reversal":
        try:
            send_market_replay_buy_alert(alert)
            alert["telegram_status"] = "SENT"
        except Exception as exc:
            alert["telegram_status"] = "FAILED"
            alert["telegram_error"] = str(exc)[:220]
            state["errors"].append(f"{symbol} · {strategy}: {str(exc)[:220]}")
    else:
        alert["telegram_status"] = "DASHBOARD ONLY · AI NOT CONFIRMED"
    state["alerts"].append(alert)

def _replay_opening_gain(candle, gain_mode):
    if not candle:
        return None
    if gain_mode == "low_high":
        base = float(candle.get("low") or 0)
        return ((float(candle.get("high") or 0) - base) / base * 100) if base > 0 else None
    base = float(candle.get("open") or 0)
    return ((float(candle.get("close") or 0) - base) / base * 100) if base > 0 else None


def _process_replay_step(state, step_index):
    stamp = state["timestamps"][step_index]
    trade_day = date.fromisoformat(state["date"])
    interval_minutes = int(state.get("analysis_timeframe_minutes", 15))
    for symbol, all_rows in state["candles_by_symbol"].items():
        opening = next(
            (row for row in all_rows if row["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)),
            None,
        )
        if opening is None or opening["timestamp"] > stamp:
            continue
        if symbol not in state["eligibility_checked"]:
            state["eligibility_checked"].append(symbol)
            gain_value = _replay_opening_gain(opening, state.get("gain_mode", "open_close"))
            opening_close = float(opening.get("close") or 0)
            opening_volume = int(opening.get("volume") or 0)
            minimum_volume = int(state.get("min_opening_volume", 10000))
            minimum_price = float(state.get("min_price", MIN_REPLAY_PRICE))
            maximum_price = float(state.get("max_price", MAX_REPLAY_PRICE))
            minimum_gain = float(state.get("min_gain_pct", 3.0))
            maximum_gain = float(state.get("max_gain_pct", 9.0))
            tf = state.get("analysis_timeframe", "15m")
            if not minimum_price <= opening_close <= maximum_price:
                reason = f"Opening {tf} candle close ₹{opening_close:,.2f} is outside the ₹{minimum_price:,.0f}–₹{maximum_price:,.0f} price range."
            elif gain_value is None or not minimum_gain <= gain_value <= maximum_gain:
                reason = f"Opening {tf} candle gain is outside {minimum_gain:.2f}%–{maximum_gain:.2f}%."
            elif opening_volume < minimum_volume:
                reason = f"Opening {tf} candle volume {opening_volume:,} is below the {minimum_volume:,}-share minimum."
            else:
                reason = ""
            if reason:
                state["excluded_symbols"].append({
                    "symbol": symbol,
                    "gain_pct": None if gain_value is None else float(gain_value),
                    "volume": opening_volume,
                    "reason": reason,
                })
            else:
                state["eligible_symbols"].append({
                    "symbol": symbol,
                    "gain_pct": float(gain_value),
                    "open": float(opening["open"]),
                    "close": float(opening["close"]),
                    "volume": opening_volume,
                    "candle_time": opening["timestamp"].astimezone(IST).strftime("%H:%M"),
                })
        if symbol not in {item["symbol"] for item in state["eligible_symbols"]}:
            continue

        gain = _replay_opening_gain(opening, state.get("gain_mode", "open_close"))
        strategy_rows = state.get("candles_15m_by_symbol", {}).get(symbol, [])
        strategy_cutoff = stamp + timedelta(minutes=interval_minutes)
        strategy_visible = [
            row for row in strategy_rows
            if row["timestamp"] + timedelta(minutes=15) <= strategy_cutoff
        ]
        strategy_opening = next(
            (row for row in strategy_rows if row["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)),
            None,
        )
        if not strategy_visible or strategy_opening is None or gain is None:
            continue
        processed_map = state.setdefault("strategy_processed", {})
        processed_until = processed_map.get(symbol, "")
        for strategy_index, strategy_row in enumerate(strategy_visible):
            strategy_stamp = strategy_row["timestamp"]
            if processed_until and strategy_stamp.isoformat() <= processed_until:
                continue
            visible_strategy = strategy_visible[:strategy_index + 1]

            if state.get("strategy_1_enabled", True):
                opening_signal = detect_opening_range_buy(visible_strategy)
            else:
                opening_signal = None
            if opening_signal and opening_signal["breakout_candle_time"] == strategy_stamp:
                entry = float(opening_signal["entry_level"])
                stop = float(opening_signal["invalidation_level"])
                _send_replay_signal(
                    state, symbol, "Strategy 1 · Opening Range", strategy_stamp, entry, stop,
                    f"Opening range breakout · global {state.get('analysis_timeframe')} gain {gain:.2f}% · breakout above ₹{entry:.2f}",
                )

            if state.get("strategy_3_enabled", True):
                reversal_signal = detect_bullish_reversal_breakout(visible_strategy, trade_day, strategy_opening)
            else:
                reversal_signal = None
            if reversal_signal and reversal_signal["confirmation_candle_time"] == strategy_stamp:
                entry = float(reversal_signal["entry_level"])
                stop = float(reversal_signal["invalidation_level"])
                _send_replay_signal(
                    state, symbol, "Strategy 3 · Price Action Reversal", strategy_stamp, entry, stop,
                    f"Support rejection + bullish structure shift + retest hold · score {reversal_signal['quality_score']}/{reversal_signal['quality_max_score']} · global opening gain {gain:.2f}%",
                )

            fib_signals = []
            if state.get("strategy_2_enabled", True):
                fib_levels = calculate_fib_levels(strategy_opening["low"], strategy_opening["high"])
                fib_signals = detect_fib_reversal_sequences(visible_strategy, fib_levels)
            for fib_signal in fib_signals:
                if fib_signal["candle_time"] == strategy_stamp:
                    entry = float(fib_signal["candle_close"])
                    stop = float(fib_signal["invalidation_price"])
                    _send_replay_signal(
                        state, symbol, "Strategy 2 · Fibonacci Reversal", strategy_stamp, entry, stop,
                        f"Fib {float(fib_signal['fib_ratio']):.3f} sweep/reclaim + A/B/C/D confirmation · global opening gain {gain:.2f}%",
                    )

            if state.get("strategy_4_enabled", True):
                box_signal = detect_box_range_breakout(visible_strategy)
            else:
                box_signal = None
            if box_signal and box_signal["signal_time"] == strategy_stamp:
                entry = float(box_signal["entry_price"])
                stop = float(box_signal["stop_price"])
                _send_replay_signal(
                    state, symbol, "Strategy 4 · Box Range Breakout + Retest", strategy_stamp, entry, stop,
                    f"Bullish close above consolidation box ₹{box_signal['box_high']:.2f}, followed by bullish retest hold · box low ₹{box_signal['box_low']:.2f} · {box_signal['box_candles']} box candles · upper/lower touches {box_signal['upper_touches']}/{box_signal['lower_touches']} · global opening gain {gain:.2f}%",
                )
            processed_map[symbol] = strategy_stamp.isoformat()
    if state.get("strategy_5_enabled", True):
        eligible_symbols = {item["symbol"] for item in state.get("eligible_symbols", [])}
        for symbol in eligible_symbols:
            rows_15m = state.get("candles_15m_by_symbol", {}).get(symbol, [])
            rows_1h = state.get("candles_1h_by_symbol", {}).get(symbol, [])
            rows_5m = state.get("candles_5m_by_symbol", {}).get(symbol, [])
            signal_15m = detect_opening_candle_high_breakout(
                rows_15m, 15, now=stamp, trade_date=trade_day, confirmation_candles=rows_5m
            )
            signal_1h = detect_opening_candle_high_breakout(
                rows_1h, 60, now=stamp, trade_date=trade_day, confirmation_candles=rows_5m
            )
            for signal in (signal_15m, signal_1h):
                if not signal or signal["breakout_candle_time"] + timedelta(minutes=5) > stamp:
                    continue
                _send_replay_signal(
                    state, symbol, f"Strategy 5 · {signal['timeframe']} Opening Close Breakout" if signal["timeframe"] == "15m" else f"Strategy 5 · {signal['timeframe']} Opening High Breakout",
                    signal["breakout_candle_time"], signal["entry_price"], signal["stop_price"],
                    f"First {signal['timeframe']} candle close breakout level ₹{signal.get('breakout_level', signal['opening_high']):.2f} / low ₹{signal['opening_low']:.2f}; green 5m confirmation candle opened at ₹{signal['breakout_open']:.2f} and closed above the level at ₹{signal['breakout_close']:.2f}.",
                )
    _process_oxion_replay_step(state, stamp)


def _run_replay_ai_batches(payloads, replay_timestamp):
    results = []
    for offset in range(0, len(payloads), 6):
        batch = payloads[offset:offset + 6]
        requested = {item["symbol"]: item for item in batch}
        try:
            response = analyze_replay_reversal_candidates(batch, replay_timestamp)
            candidates = response.get("candidates") if isinstance(response, dict) else None
            returned = {
                str(item.get("symbol", "")).strip().upper()
                for item in candidates if isinstance(item, dict)
            } if isinstance(candidates, list) else set()
            results.append({
                "symbols": sorted(returned.intersection(requested)),
                "response": response,
            })
            for symbol in sorted(set(requested) - returned):
                try:
                    retry_response = analyze_replay_reversal_candidates([requested[symbol]], replay_timestamp)
                    results.append({"symbols": [symbol], "response": retry_response})
                except Exception as retry_error:
                    results.append({
                        "symbols": [symbol],
                        "error": f"Individual retry failed: {str(retry_error)[:240]}",
                    })
        except Exception as exc:
            provider_error = str(exc)
            if any(code in provider_error for code in ("HTTP 402", "HTTP 429")):
                for symbol in requested:
                    results.append({
                        "symbols": [symbol],
                        "error": f"Provider-level failure; individual retry skipped: {provider_error[:240]}",
                    })
                break
            for symbol, stock in requested.items():
                try:
                    retry_response = analyze_replay_reversal_candidates([stock], replay_timestamp)
                    results.append({"symbols": [symbol], "response": retry_response})
                except Exception as retry_error:
                    results.append({
                        "symbols": [symbol],
                        "error": f"Batch failed ({str(exc)[:120]}); individual retry failed ({str(retry_error)[:160]}).",
                    })
    return results


def _apply_replay_ai_results(state, pending, batch_results):
    stock_lookup = pending["stock_lookup"]
    replay_clock_key = pending["replay_clock_key"]
    replay_cutoff = pending["replay_cutoff"]
    for batch_result in batch_results:
        if batch_result.get("error"):
            error = batch_result["error"]
            state["errors"].append(
                f"AI replay at {replay_clock_key}: {error[:220]}"
            )
            state["oxion_results"].append({
                "time": replay_clock_key, "symbol": ", ".join(batch_result["symbols"]),
                "decision": "ERROR", "reason": error[:300],
            })
            continue
        response = batch_result.get("response") or {}
        candidates = response.get("candidates")
        if not isinstance(candidates, list):
            state["oxion_results"].append({
                "time": replay_clock_key, "symbol": ", ".join(batch_result["symbols"]),
                "decision": "ERROR", "reason": "AI response has no candidates array.",
            })
            continue
        seen = set()
        expected_symbols = set(batch_result.get("symbols", []))
        for candidate in candidates:
            symbol = str(candidate.get("symbol", "")).strip().upper() if isinstance(candidate, dict) else ""
            if symbol not in stock_lookup or symbol not in expected_symbols or symbol in seen:
                state["oxion_results"].append({
                    "time": replay_clock_key, "symbol": symbol or "UNKNOWN",
                    "decision": "REJECTED",
                    "reason": "Unknown, out-of-batch or duplicate symbol in model response.",
                })
                continue
            seen.add(symbol)
            valid, reason = validate_replay_candidate(
                candidate, stock_lookup[symbol], replay_cutoff
            )
            if reason:
                decision = str(candidate.get("decision", "UNKNOWN")).upper() if isinstance(candidate, dict) else "UNKNOWN"
                state["oxion_results"].append({
                    "time": replay_clock_key, "symbol": symbol,
                    "decision": decision if decision != "BUY" else "REJECTED",
                    "confidence": candidate.get("confidence") if isinstance(candidate, dict) else None,
                    "reason": reason,
                })
                continue
            details = (
                f"AI bullish pullback · {valid['reversal_type']} · confidence {valid['confidence']}% · "
                f"Structure: {valid.get('trend_structure', '')} · Pullback: {valid.get('pullback_zone', '')} · "
                f"Trigger: {valid.get('trigger_evidence', '')} · "
                f"AI target 1 ₹{valid['target_1']:.2f} · AI target 2 ₹{valid['target_2']:.2f} · "
                f"latest replay close ₹{valid['latest_close']:.2f} · "
                f"evidence: {', '.join(valid['evidence_candle_times'])} · "
                f"why: {valid['rationale']} · invalidation: {valid['invalidation']}"
            )
            trigger_stamp = datetime.fromisoformat(valid["reversal_candle_time"])
            _send_replay_signal(
                state, symbol, "AI · Historical Reversal", trigger_stamp,
                valid["entry_price"], valid["stop_loss"], details
            )
            state["oxion_results"].append({
                "time": replay_clock_key, "symbol": symbol, "decision": "BUY",
                "confidence": valid["confidence"], "reason": valid["rationale"],
                "trend_structure": valid.get("trend_structure", ""),
                "pullback_zone": valid.get("pullback_zone", ""),
                "trigger_evidence": valid.get("trigger_evidence", ""),
                "entry": valid["entry_price"], "stop": valid["stop_loss"],
                "target_1": valid["target_1"], "target_2": valid["target_2"],
                "telegram": "SENT" if any(
                    a["symbol"] == symbol and a["strategy"] == "AI · Historical Reversal"
                    and a["signal_time"] == trigger_stamp.astimezone(IST).strftime("%H:%M")
                    for a in state["alerts"]
                ) else "NOT SENT",
            })
        for missing_symbol in sorted(expected_symbols - seen):
            state["oxion_results"].append({
                "time": replay_clock_key, "symbol": missing_symbol,
                "decision": "ERROR",
                "reason": "AI response omitted this requested stock; it was not treated as NO_TRADE or silently skipped.",
            })


def _collect_replay_ai_results(state):
    pending_items = state.setdefault("oxion_pending", [])
    remaining = []
    for pending in pending_items:
        future = pending["future"]
        if not future.done():
            remaining.append(pending)
            continue
        try:
            batch_results = future.result()
            _apply_replay_ai_results(state, pending, batch_results)
        except Exception as exc:
            state["errors"].append(
                f"AI replay at {pending['replay_clock_key']}: {str(exc)[:220]}"
            )
            state["oxion_results"].append({
                "time": pending["replay_clock_key"], "symbol": "BATCH",
                "decision": "ERROR", "reason": str(exc)[:300],
            })
    state["oxion_pending"] = remaining


def _process_oxion_replay_step(state, stamp):
    from multi_timeframe import get_timeframe_readiness as _get_timeframe_readiness

    if not state.get("oxion_enabled", False):
        return
    stamp_key = stamp.isoformat()
    interval_minutes = int(state.get("analysis_timeframe_minutes", 15))
    replay_clock_key = (stamp + timedelta(minutes=interval_minutes)).isoformat()
    if stamp_key in state.setdefault("oxion_analyzed_timestamps", []):
        return
    if state.get("oxion_pending"):
        state["oxion_results"].append({
            "time": replay_clock_key, "symbol": "BATCH", "decision": "ERROR",
            "reason": "Replay attempted to submit another AI job before the previous job completed.",
        })
        return
    state["oxion_analyzed_timestamps"].append(stamp_key)
    eligible = {item["symbol"]: item for item in state.get("eligible_symbols", [])}
    payloads = []
    stock_lookup = {}
    for symbol, gain_info in eligible.items():
        replay_cutoff = stamp + timedelta(minutes=interval_minutes)
        rows = [
            row for row in state.get("candles_15m_by_symbol", {}).get(symbol, [])
            if row["timestamp"] + timedelta(minutes=15) <= replay_cutoff
        ]
        rows_5m = state.get("candles_5m_by_symbol", {}).get(symbol, [])
        rows_1h = state.get("candles_1h_by_symbol", {}).get(symbol, [])
        readiness = _get_timeframe_readiness(rows_1h, rows, rows_5m, replay_cutoff)
        if not readiness["ready"]:
            state.setdefault("oxion_readiness", {})[symbol] = {
                "time": replay_clock_key,
                "counts": readiness["counts"],
                "required": readiness["required"],
                "missing": readiness["missing"],
            }
            continue
        payload = build_replay_timeframe_payload(
            symbol, company_by_symbol.get(symbol, symbol), gain_info["gain_pct"],
            rows_1h, rows, rows_5m, replay_cutoff, state.get("analysis_timeframe", "15m"), state.get("gain_mode", "open_close")
        )
        if payload:
            payloads.append(payload)
            stock_lookup[symbol] = payload
            state.setdefault("oxion_readiness", {}).pop(symbol, None)
        else:
            state.setdefault("oxion_readiness", {})[symbol] = {
                "time": replay_clock_key,
                "reason": "Timeframe data changed during payload preparation.",
            }
    if not payloads:
        return
    future = _replay_ai_executor().submit(
        _run_replay_ai_batches, payloads, replay_cutoff.isoformat()
    )
    state.setdefault("oxion_pending", []).append({
        "future": future,
        "stock_lookup": stock_lookup,
        "replay_cutoff": replay_cutoff,
        "replay_clock_key": replay_clock_key,
    })


state = st.session_state.get("market_replay_state")
if state and state.get("date") == selected_day.isoformat() and (
    state.get("analysis_timeframe") != ANALYSIS_TIMEFRAME
    or round(float(state.get("min_gain_pct", 3.0)), 4) != round(GLOBAL_SETTINGS["min_gain_pct"], 4)
    or round(float(state.get("max_gain_pct", 9.0)), 4) != round(GLOBAL_SETTINGS["max_gain_pct"], 4)
    or state.get("gain_mode", "open_close") != GLOBAL_SETTINGS["gain_mode"]
):
    st.warning("Global settings changed after this replay was created. The old replay session has been cleared; press START MARKET to apply the new settings.")
    st.session_state.pop("market_replay_state", None)
    state = None

if state and state.get("date") == selected_day.isoformat():
    @st.fragment(run_every="1s")
    def replay_panel():
        current = st.session_state.get("market_replay_state")
        if not current or current.get("date") != selected_day.isoformat():
            return
        _collect_replay_ai_results(current)

        if current["status"] == "running":
            ai_waiting = bool(current.get("oxion_enabled") and current.get("oxion_pending"))
            if not ai_waiting:
                now_tick = clock.monotonic()
                elapsed = now_tick - current["last_tick"]
                interval = max(current["seconds_per_candle"], 1)
                if elapsed >= interval:
                    next_index = current["index"] + 1
                    if next_index < len(current["timestamps"]):
                        _process_replay_step(current, next_index)
                        current["index"] = next_index
                        current["last_tick"] = clock.monotonic()
                    if current["index"] >= len(current["timestamps"]) - 1 and not current.get("oxion_pending"):
                        current["status"] = "completed"
                        if current.get("oxion_enabled") and not current.get("oxion_readiness_finalized"):
                            for symbol, readiness in current.get("oxion_readiness", {}).items():
                                missing = readiness.get("missing", {})
                                reason = "; ".join(
                                    f"{tf}: {detail.get('available', 0)}/{detail.get('required', 0)} completed candles"
                                    for tf, detail in missing.items()
                                ) or readiness.get("reason", "Timeframe data was unavailable.")
                                current["oxion_results"].append({
                                    "time": readiness.get("time", current["date"]),
                                    "symbol": symbol,
                                    "decision": "INSUFFICIENT DATA",
                                    "reason": f"Replay ended before all required timeframe data became available. {reason}",
                                })
                            current["oxion_readiness_finalized"] = True
            elif current.get("oxion_pending"):
                st.info("⏸️ Replay paused: waiting for AI to finish every eligible stock at this candle. No next candle will be revealed until this batch is complete.")
            st.session_state["market_replay_state"] = current

        idx = current["index"]
        if idx < 0:
            simulated_clock = "09:15"
            st.info(f"Market opened at 09:15 IST. First completed {current.get('analysis_timeframe', '15m')} candle will appear after the first replay interval.")
        else:
            latest_stamp = current["timestamps"][idx].astimezone(IST)
            simulated_clock = (latest_stamp + timedelta(minutes=int(current.get("analysis_timeframe_minutes", 15)))).strftime("%H:%M")
            st.success(f"SIMULATED MARKET TIME · {simulated_clock} IST")
        total = len(current["timestamps"])
        progress_value = max(idx + 1, 0) / max(total, 1)
        st.progress(progress_value, text=f"Historical candles revealed: {max(idx + 1, 0)}/{total}")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Replay date", current["date"])
        m2.metric("Simulated time", simulated_clock)
        m3.metric(f"Eligible stocks · {current.get('min_gain_pct', 3):.1f}%–{current.get('max_gain_pct', 9):.1f}%", f"{len(current['eligible_symbols']):,}")
        m4.metric("AI-confirmed Telegram BUYs", f"{sum(1 for a in current['alerts'] if a['strategy'] == 'AI · Historical Reversal' and a.get('telegram_status') == 'SENT'):,}")

        st.markdown(f"#### Mandatory stock selection · 09:15 {current.get('analysis_timeframe', '15m')} candle")
        selected_count = len(current.get("manually_selected_symbols", []))
        selection_text = f"Manual selection: {selected_count} stock(s)." if selected_count else "Manual selection: none — all archived stocks are tested."
        st.caption(f"{selection_text} Before any of the four strategies or AI receive a stock, it must pass ALL filters: opening {current.get('analysis_timeframe', '15m')} candle close ₹{current.get('min_price', MIN_REPLAY_PRICE):,.0f}–₹{current.get('max_price', MAX_REPLAY_PRICE):,.0f}, gain {current.get('min_gain_pct', 3):.2f}%–{current.get('max_gain_pct', 9):.2f}%, and opening candle volume ≥ {current.get('min_opening_volume', 10000):,} shares. Strategy outputs are not sent to AI and do not generate replay Telegram BUY alerts.")
        if current["eligible_symbols"]:
            eligible_frame = pd.DataFrame(current["eligible_symbols"])
            eligible_frame = eligible_frame.rename(columns={
                "symbol": "Symbol",
                "gain_pct": "09:15 candle gain %",
                "open": "09:15 open",
                "close": "Opening close",
                "volume": "09:15 candle volume (shares)",
                "candle_time": "Candle start",
            })
            eligible_frame["09:15 candle gain %"] = eligible_frame["09:15 candle gain %"].map(lambda value: f"{value:.2f}%")
            st.dataframe(eligible_frame, width="stretch", hide_index=True, height=220)
        elif current["index"] >= 0:
            st.info("No stocks have passed the mandatory ₹100–₹3,000 price, configured opening-gain, and minimum-volume filters yet.")
        st.caption(f"Eligibility checked: {len(current['eligibility_checked'])}/{len(current['symbols'])} · Passed both filters: {len(current['eligible_symbols'])} · Excluded: {len(current['excluded_symbols'])}")
        if current["excluded_symbols"]:
            with st.expander(f"Excluded stocks and filter reasons ({len(current['excluded_symbols'])})"):
                excluded_frame = pd.DataFrame(current["excluded_symbols"])
                excluded_frame = excluded_frame.rename(columns={
                    "symbol": "Symbol",
                    "gain_pct": "09:15 candle gain %",
                    "volume": "09:15 candle volume",
                    "reason": "Exclusion reason",
                })
                st.dataframe(excluded_frame, width="stretch", hide_index=True, height=240)

        controls = st.columns(3)
        if current["status"] == "running":
            if controls[0].button("⏸ Pause", key="market_replay_pause"):
                current["status"] = "paused"
                st.session_state["market_replay_state"] = current
                st.rerun()
        elif current["status"] == "paused":
            if controls[0].button("▶ Resume", key="market_replay_resume"):
                current["status"] = "running"
                current["last_tick"] = clock.monotonic()
                st.session_state["market_replay_state"] = current
                st.rerun()
        else:
            controls[0].button("✓ Session completed", disabled=True, key="market_replay_done")
        if controls[1].button("↺ Reset session", key="market_replay_reset"):
            st.session_state.pop("market_replay_state", None)
            st.rerun()
        controls[2].caption(f"{current['seconds_per_candle']} sec / candle")

        eligible_symbols = sorted(item["symbol"] for item in current["eligible_symbols"])
        visible_rows = []
        if idx >= 0:
            current_stamp = current["timestamps"][idx]
            for symbol in eligible_symbols:
                rows = current["candles_by_symbol"].get(symbol, [])
                row = next((item for item in reversed(rows) if item["timestamp"] <= current_stamp), None)
                if row:
                    visible_rows.append({
                        "Symbol": symbol,
                        "Company": company_by_symbol.get(symbol, symbol),
                        "Candle time": row["timestamp"].astimezone(IST).strftime("%H:%M"),
                        "Open": float(row["open"]),
                        "High": float(row["high"]),
                        "Low": float(row["low"]),
                        "Close": float(row["close"]),
                        "Volume": int(row.get("volume", 0)),
                    })
        st.markdown(f"#### Selected stocks · passed {current.get('min_gain_pct', 3):.1f}%–{current.get('max_gain_pct', 9):.1f}% filter only")
        if visible_rows:
            market_frame = pd.DataFrame(visible_rows).sort_values("Symbol")
            st.dataframe(market_frame, width="stretch", hide_index=True, height=360)
            selected_chart_symbol = st.selectbox("Chart symbol · eligible stocks only", eligible_symbols, key="market_replay_chart_symbol")
            chart_rows = [row for row in current["candles_by_symbol"][selected_chart_symbol] if idx >= 0 and row["timestamp"] <= current["timestamps"][idx]]
            if chart_rows:
                chart_frame = pd.DataFrame(chart_rows)
                opening_candle = next(
                    row for row in current["candles_by_symbol"][selected_chart_symbol]
                    if row["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)
                )
                chart_figure = build_stock_chart(
                    chart_frame,
                    selected_chart_symbol,
                    selected_day,
                    float(opening_candle["low"]),
                    float(opening_candle["high"]),
                    current.get("analysis_timeframe", "15m"),
                )
                st.plotly_chart(
                    chart_figure,
                    width="stretch",
                    config={
                        "scrollZoom": True,
                        "displaylogo": False,
                        "displayModeBar": True,
                        "responsive": True,
                        "doubleClick": "reset",
                        "modeBarButtonsToRemove": ["select2d", "lasso2d"],
                        "modeBarButtonsToAdd": ["drawline", "drawrect", "eraseshape"],
                    },
                )
        elif not eligible_symbols:
            st.info("No stocks have passed the mandatory ₹100–₹3,000 price, configured opening-gain, and minimum-volume filters yet.")
        else:
            st.info("Waiting for the first completed candle from the selected stocks.")

        st.markdown("#### Replay signal log · strategy signals are dashboard-only")
        if current["alerts"]:
            alert_frame = pd.DataFrame([{
                "Symbol": item["symbol"],
                "Strategy": item["strategy"],
                "Signal time": item["signal_time"],
                "Entry": item["entry"],
                "Stop": item["stop"],
                "2R target reference": item["target"],
                "Telegram": item["telegram_status"],
            } for item in current["alerts"]])
            st.dataframe(alert_frame, width="stretch", hide_index=True)
            for alert_index, alert in enumerate(current["alerts"]):
                with st.expander(f"{alert['symbol']} · {alert['strategy']} · {alert['signal_time']} · {alert['telegram_status']}"):
                    st.write(alert["details"])
                    st.write(f"Entry ₹{alert['entry']:.2f} · Stop ₹{alert['stop']:.2f} · 2R target reference ₹{alert['target']:.2f}")
                    if alert.get("telegram_error"):
                        st.error(alert["telegram_error"])
        else:
            st.info("No strategy signals or AI-confirmed BUY alerts have appeared yet. Strategy signals stay in this dashboard; only validated AI BUY decisions are sent to Telegram.")

        oxion_rows = current.get("oxion_results", [])
        display_oxion_rows = oxion_rows
        st.markdown("#### 🧠 Global AI historical reversal analysis")
        st.caption(f"Independent AI analysis: 1H trend → 15M reversal/pullback → 5M completed trigger; opening eligibility uses {current.get('analysis_timeframe', '15m')}. The four strategy engines are not model inputs. Only completed AI results appear in this table/export; in-progress batches are shown separately and are never exported as decisions.")
        if display_oxion_rows:
            oxion_frame = pd.DataFrame([{
                "Replay time": pd.to_datetime(item["time"]).tz_convert(IST).strftime("%H:%M") if pd.to_datetime(item["time"]).tzinfo else pd.to_datetime(item["time"]).strftime("%H:%M"),
                "Symbol": item.get("symbol"),
                "Decision": item.get("decision"),
                "Confidence": item.get("confidence"),
                "Entry": item.get("entry"),
                "Stop": item.get("stop"),
                "Target 1": item.get("target_1"),
                "Target 2": item.get("target_2"),
                "Telegram": item.get("telegram"),
                "Bullish structure": item.get("trend_structure"),
                "Pullback zone": item.get("pullback_zone"),
                "Trigger": item.get("trigger_evidence"),
                "Reason": item.get("reason"),
            } for item in display_oxion_rows[-200:]])
            st.dataframe(oxion_frame, width="stretch", hide_index=True, height=280)
        elif current.get("oxion_enabled"):
            pending_count = len(current.get("oxion_pending", []))
            if pending_count:
                pending = current["oxion_pending"][0]
                queue_provider = get_active_reversal_provider()
                queue_status = get_ai_queue_status().get(queue_provider, {})
                st.info(f"AI is analysing {len(pending.get('stock_lookup', {}))} eligible stocks in sequential batches. Replay is paused until every stock has a recorded result.")
                st.caption(f"Shared {queue_provider} queue · request active: {'Yes' if queue_status.get('active') else 'No'} · waiting requests: {queue_status.get('waiting', 0)}. Live reversal analysis and AI Chat are prioritised ahead of replay.")
            elif current["status"] == "completed":
                st.success("Replay completed. All submitted AI analyses have finished.")
            else:
                st.info(f"AI analyses each eligible stock using completed 1H, 15M and 5M candles; opening eligibility uses {current.get('analysis_timeframe', '15m')}. Replay waits for the complete AI batch before revealing the next candle.")
        else:
            st.info("AI reversal analysis is disabled for this replay session.")

        if current["errors"]:
            with st.expander(f"Telegram / replay errors ({len(current['errors'])})"):
                for error in current["errors"][-30:]:
                    st.write("• " + error)

        st.caption("Replay signals are historical research alerts, not live recommendations. Telegram messages are labelled TEST / HISTORICAL REPLAY. No broker orders or virtual trades are created.")

    replay_panel()
else:
    st.info(f"Prepare the selected date's genuine Yahoo Finance 1-hour, 15-minute and 5-minute data, keep TEST MODE enabled, then press START MARKET. Current global opening filter: {ANALYSIS_TIMEFRAME} · {GLOBAL_SETTINGS['min_gain_pct']:.1f}%–{GLOBAL_SETTINGS['max_gain_pct']:.1f}%.")

st.warning(
    "Data availability: Yahoo Finance intraday candles are generally limited to approximately 60 days and may omit individual symbols. "
    f"The replay advances one completed {ANALYSIS_TIMEFRAME} candle per selected wall-clock interval. The 09:15 opening-candle gain must be {GLOBAL_SETTINGS['min_gain_pct']:.2f}%–{GLOBAL_SETTINGS['max_gain_pct']:.2f}% "
    "before the four independent strategy engines or AI analyst evaluate a stock. Strategy signals are dashboard-only in Historical Replay; only validated AI BUY decisions send Telegram alerts. Future candles are never passed to the detectors or AI."
)
