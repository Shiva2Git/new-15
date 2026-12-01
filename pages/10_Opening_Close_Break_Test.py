from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import (
    get_watchlist,
    get_historical_5m_candles,
    get_historical_5m_symbols,
    save_historical_5m_candles,
    get_historical_15m_candles,
    get_historical_15m_symbols,
    save_historical_15m_candles,
    save_scan,
)
from global_settings import get_global_settings
from opening_close_break_replay import simulate_opening_close_break
from yfinance_backtest_data import download_yfinance_5m_batch, download_yfinance_15m_batch

IST = ZoneInfo("Asia/Kolkata")
SOURCE = "Yahoo Finance"
BATCH_SIZE = 20

st.set_page_config(page_title="Opening Close-Break Test", page_icon="🧪", layout="wide")
st.title("🧪 Opening Close-Break Test")
st.caption(
    "Historical, candle-by-candle simulation of the live opening-close strategy. "
    "The selected past date is treated as the simulated market day."
)

settings = get_global_settings()
st.markdown("### Strategy being tested")
rule_cols = st.columns(3)
rule_cols[0].metric("Reference candle", "09:15–09:30 · 15m")
rule_cols[1].metric("Breakout candle", "Completed 5m")
rule_cols[2].metric("Polling model", "Every 5 minutes")
st.info(
    "BUY test: after 09:30, a completed 5-minute candle must CLOSE strictly above "
    "the first 15-minute candle CLOSE. A wick/high crossing is ignored. "
    "Removal test: after 10:00, remove a stock only when both the 09:30 and 09:45 "
    "15-minute candles have completed and neither closes above the first 15-minute close."
)

today = datetime.now(IST).date()
oldest_day = today - timedelta(days=59)
date_col, watch_col = st.columns([1, 2])
with date_col:
    selected_day = st.date_input(
        "Historical market date",
        value=max(oldest_day, today - timedelta(days=1)),
        min_value=date(2000, 1, 1),
        max_value=today,
        key="opening_close_test_date",
        help="Older dates can be replayed when their candles are already saved in SQLite. Yahoo Finance downloads are generally limited to the latest 60 days.",
    )
with watch_col:
    st.write("")
    st.caption("The test starts with the saved dashboard watchlist for this exact date. If that date has no saved list, you can build a separate historical list using the normal opening scanner.")

if selected_day.weekday() >= 5:
    st.warning("This date is a weekend. Select an NSE trading day.")

watchlist = get_watchlist(selected_day.isoformat()) if selected_day.weekday() < 5 else []
if not watchlist and selected_day.weekday() < 5:
    st.warning("No saved dashboard watchlist exists for this date yet.")
    if selected_day < oldest_day:
        st.info("This date is outside Yahoo Finance's recent intraday download window. A saved dashboard watchlist is required for an older date.")
    elif st.button("Build this date's dashboard watchlist", type="primary"):
        try:
            with st.spinner("Running the same Nifty 500 opening scan for the selected historical date..."):
                selected, scanned = __import__("scanner").scan_nifty500(
                    target_date=selected_day,
                    min_gain_pct=settings["min_gain_pct"],
                    max_gain_pct=settings["max_gain_pct"],
                    gain_mode=settings["gain_mode"],
                    timeframe=settings["timeframe"],
                )
            save_scan(
                selected,
                scanned,
                "opening_close_test",
                message=(
                    f"Historical test watchlist · {settings['timeframe']} · "
                    f"{settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}%"
                ),
                trade_date=selected_day,
            )
            st.success(f"Created {len(selected)} dashboard candidates from {scanned} scanned stocks.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not build the historical watchlist: {exc}")
    st.stop()

if selected_day.weekday() >= 5:
    st.stop()

watch_frame = pd.DataFrame([dict(row) for row in watchlist])
watch_frame["symbol"] = watch_frame["symbol"].astype(str).str.upper()
watch_frame["company"] = watch_frame.get("company", watch_frame["symbol"])
available_symbols = watch_frame["symbol"].tolist()
st.success(f"Loaded {len(available_symbols)} stocks from the {selected_day:%d %b %Y} dashboard watchlist.")

selected_symbols = st.multiselect(
    "Stocks to simulate",
    options=available_symbols,
    default=available_symbols,
    key=f"opening_close_test_symbols_{selected_day.isoformat()}",
    help="All saved dashboard stocks are selected by default. Narrow the list if you want a quicker test.",
)
if not selected_symbols:
    st.info("Select at least one stock to run the test.")
    st.stop()

cached_5m = set(get_historical_5m_symbols(selected_day, SOURCE))
cached_15m = set(get_historical_15m_symbols(selected_day, SOURCE))
missing = [symbol for symbol in selected_symbols if symbol not in cached_5m or symbol not in cached_15m]
cache_col1, cache_col2, cache_col3 = st.columns(3)
cache_col1.metric("Selected stocks", len(selected_symbols))
cache_col2.metric("5m data ready", sum(symbol in cached_5m for symbol in selected_symbols))
cache_col3.metric("15m data ready", sum(symbol in cached_15m for symbol in selected_symbols))

if missing:
    st.warning(f"{len(missing)} selected stocks need historical 5m/15m candles.")
    if selected_day < oldest_day:
        st.info("The selected date is older than Yahoo Finance's intraday download window. Only candles already stored in this app can be replayed for this date.")
    elif st.button("⬇️ Download missing historical candles", type="primary", use_container_width=True):
        progress = st.progress(0, text="Preparing historical candle download...")
        errors = []
        downloaded_count = 0
        for offset in range(0, len(missing), BATCH_SIZE):
            batch = missing[offset:offset + BATCH_SIZE]
            try:
                data_15m = download_yfinance_15m_batch(batch, selected_day)
                data_5m = download_yfinance_5m_batch(batch, selected_day)
                for symbol in batch:
                    rows_15m = data_15m.get(symbol, [])
                    rows_5m = data_5m.get(symbol, [])
                    if rows_15m:
                        save_historical_15m_candles(symbol, rows_15m, SOURCE)
                    if rows_5m:
                        save_historical_5m_candles(symbol, rows_5m, SOURCE)
                    if rows_15m and rows_5m:
                        downloaded_count += 1
                    else:
                        missing_frames = []
                        if not rows_15m:
                            missing_frames.append("15m")
                        if not rows_5m:
                            missing_frames.append("5m")
                        errors.append(f"{symbol}: no {'/'.join(missing_frames)} data")
            except Exception as exc:
                errors.append(f"{', '.join(batch)}: {exc}")
            done = min(offset + len(batch), len(missing))
            progress.progress(done / len(missing), text=f"Downloaded batches: {done}/{len(missing)}")
        st.session_state[f"opening_close_test_download_{selected_day.isoformat()}"] = {
            "downloaded": downloaded_count,
            "errors": errors,
        }
        st.rerun()

download_report = st.session_state.get(f"opening_close_test_download_{selected_day.isoformat()}")
if download_report:
    st.caption(f"Last download: {download_report['downloaded']} stocks received both timeframes.")
    if download_report["errors"]:
        with st.expander("Stocks with missing historical candles"):
            st.write("\n".join(download_report["errors"][:100]))

st.divider()
st.markdown("### Replay controls")
clock_key = f"opening_close_test_clock_{selected_day.isoformat()}"
if clock_key not in st.session_state:
    st.session_state[clock_key] = 555
reset_col, step_col, end_col = st.columns(3)
with reset_col:
    if st.button("↺ Reset to 09:15", use_container_width=True, key=f"reset_{selected_day.isoformat()}"):
        st.session_state[clock_key] = 555
with step_col:
    if st.button("▶ Next 5-minute candle", use_container_width=True, key=f"step_{selected_day.isoformat()}"):
        st.session_state[clock_key] = min(930, int(st.session_state[clock_key]) + 5)
with end_col:
    if st.button("⏩ End of session", use_container_width=True, key=f"end_{selected_day.isoformat()}"):
        st.session_state[clock_key] = 930
sim_col, speed_col = st.columns([2, 1])
with sim_col:
    simulated_minute = st.slider(
        "Treat this as the current market time (IST)",
        min_value=555,
        max_value=930,
        value=555,
        step=5,
        key=clock_key,
    )
with speed_col:
    st.metric("Simulated market time", f"{simulated_minute // 60:02d}:{simulated_minute % 60:02d} IST")
simulated_now = datetime.combine(
    selected_day,
    time(simulated_minute // 60, simulated_minute % 60),
    tzinfo=IST,
)
st.caption(
    f"Replay snapshot: {selected_day:%A, %d %B %Y} at {simulated_now:%H:%M} IST. "
    "Only candles whose full 5m/15m duration has ended by this simulated time are considered."
)

rows = []
candle_audit = []
data_errors = []
company_lookup = dict(zip(watch_frame["symbol"], watch_frame["company"]))
for symbol in selected_symbols:
    candles_5m = get_historical_5m_candles(symbol, selected_day, SOURCE)
    candles_15m = get_historical_15m_candles(symbol, selected_day, SOURCE)
    if not candles_5m or not candles_15m:
        data_errors.append(symbol)
        continue
    result = simulate_opening_close_break(
        symbol=symbol,
        company=str(company_lookup.get(symbol, symbol)),
        candles_5m=candles_5m,
        candles_15m=candles_15m,
        simulated_now=simulated_now,
    )
    rows.append(result)
    for candle in result.get("completed_5m_candles", []):
        candle_audit.append({
            "Symbol": symbol,
            "5m candle": candle["timestamp"].strftime("%H:%M"),
            "Open (₹)": candle["open"],
            "High (₹)": candle["high"],
            "Low (₹)": candle["low"],
            "Close (₹)": candle["close"],
            "Above first 15m close": candle["close"] > (result.get("first_15m_close") or float("inf")),
            "BUY trigger": bool(result.get("buy_candle_time") == candle["timestamp"]),
        })

if data_errors:
    st.warning("Historical data is still missing for: " + ", ".join(data_errors))

if not rows:
    st.info("No stocks have both 5m and 15m historical candles cached. Download the missing data above, then rerun.")
    st.stop()

result_frame = pd.DataFrame([{
    "Symbol": item["symbol"],
    "Company": item["company"],
    "First 15m close (₹)": item.get("first_15m_close"),
    "2nd 15m close (₹)": item.get("second_15m_close"),
    "3rd 15m close (₹)": item.get("third_15m_close"),
    "First 5m confirmation": item.get("buy_candle_time").strftime("%H:%M") if item.get("buy_candle_time") else "—",
    "5m confirmation close (₹)": item.get("buy_candle_close"),
    "15m filter": item["filter_status"],
    "Test result": item["status"],
} for item in rows])

buy_count = sum(bool(item.get("buy_candle_time")) for item in rows)
removed_count = sum(item["filter_status"] == "REMOVED" for item in rows)
retained_count = sum(item["filter_status"] == "RETAINED" for item in rows)
pending_count = sum(item["filter_status"] in {"PENDING", "WAITING_FOR_FIRST_15M", "INCOMPLETE_DATA"} for item in rows)
metrics = st.columns(4)
metrics[0].metric("5m BUY conditions", buy_count)
metrics[1].metric("Passed 15m filter", retained_count)
metrics[2].metric("Removed by 10:00 rule", removed_count)
metrics[3].metric("Pending / missing", pending_count)

st.markdown("### Stock-by-stock result")
st.dataframe(
    result_frame,
    use_container_width=True,
    hide_index=True,
    column_config={
        "First 15m close (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "2nd 15m close (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "3rd 15m close (₹)": st.column_config.NumberColumn(format="₹%.2f"),
        "5m confirmation close (₹)": st.column_config.NumberColumn(format="₹%.2f"),
    },
)
st.download_button(
    "⬇️ Download simulation results CSV",
    result_frame.to_csv(index=False).encode("utf-8"),
    f"opening_close_break_test_{selected_day.isoformat()}_{simulated_minute}.csv",
    "text/csv",
)

st.markdown("### 5-minute candle audit")
if candle_audit:
    audit_frame = pd.DataFrame(candle_audit)
    triggered = audit_frame[audit_frame["BUY trigger"]]
    st.caption(
        f"Showing {len(audit_frame):,} completed 5-minute candles. "
        f"{len(triggered)} first-confirmation candle(s) triggered the close-above rule."
    )
    st.dataframe(audit_frame, use_container_width=True, hide_index=True)
else:
    st.caption("No completed 5-minute candles are available yet for this replay time.")

st.warning(
    "TEST MODE ONLY · No Telegram messages are sent and no broker orders are placed. "
    "Replay itself never removes or edits dashboard stocks; the optional build action only creates a missing historical-date watchlist."
)
