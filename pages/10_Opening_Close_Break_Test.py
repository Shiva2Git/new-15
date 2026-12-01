from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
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

st.set_page_config(page_title="Opening Close-Break Test", page_icon="⏪", layout="wide")
st.title("⏪ Opening Close-Break Replay")
st.caption("Replay a past NSE session candle by candle, using the same opening 15m reference and completed 5m close confirmation as the live monitor. Test mode only — no broker orders or Telegram alerts.")

settings = get_global_settings()
today = datetime.now(IST).date()
oldest_day = today - timedelta(days=59)

with st.container(border=True):
    st.markdown("#### 1. Select historical market")
    date_col, status_col, source_col = st.columns([1.35, 1, 1])
    with date_col:
        selected_day = st.date_input(
            "Historical NSE trading date",
            value=max(oldest_day, today - timedelta(days=1)),
            min_value=date(2000, 1, 1),
            max_value=today,
            key="opening_close_test_date",
            help="Older dates can be replayed when their candles are already stored in this app. Yahoo Finance intraday downloads are generally limited to the latest 60 days.",
        )
    with status_col:
        st.metric("Replay mode", "HISTORICAL")
    with source_col:
        st.metric("Candle source", SOURCE)

if selected_day.weekday() >= 5:
    st.warning("The selected date is a weekend. Choose a historical NSE trading day.")
    st.stop()

watchlist = get_watchlist(selected_day.isoformat())
if not watchlist:
    st.warning("No saved dashboard watchlist exists for this date.")
    if selected_day < oldest_day:
        st.info("This date is outside Yahoo Finance's recent intraday download window. A saved dashboard watchlist is required for an older date.")
    elif st.button("Build this date's dashboard watchlist", type="primary"):
        try:
            with st.spinner("Running the normal Nifty 500 opening scan for the selected historical date..."):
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
                message=f"Historical test watchlist · {settings['timeframe']} · {settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}%",
                trade_date=selected_day,
            )
            st.success(f"Created {len(selected)} historical candidates from {scanned} scanned stocks.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not build the historical watchlist: {exc}")
    st.stop()

watch_frame = pd.DataFrame([dict(row) for row in watchlist])
watch_frame["symbol"] = watch_frame["symbol"].astype(str).str.upper()
if "company" not in watch_frame.columns:
    watch_frame["company"] = watch_frame["symbol"]
else:
    watch_frame["company"] = watch_frame["company"].fillna(watch_frame["symbol"])
available_symbols = watch_frame["symbol"].tolist()

with st.container(border=True):
    st.markdown("#### 2. Replay universe and historical data")
    st.caption(f"Loaded {len(available_symbols)} stocks from the dashboard watchlist saved for {selected_day:%d %b %Y}. This replay does not change that watchlist.")
    selected_symbols = st.multiselect(
        "Stocks to simulate",
        options=available_symbols,
        default=available_symbols,
        key=f"opening_close_test_symbols_{selected_day.isoformat()}",
        help="All saved dashboard stocks are selected by default.",
    )
    cached_5m = set(get_historical_5m_symbols(selected_day, SOURCE))
    cached_15m = set(get_historical_15m_symbols(selected_day, SOURCE))
    missing = [symbol for symbol in selected_symbols if symbol not in cached_5m or symbol not in cached_15m]
    data_cols = st.columns(4)
    data_cols[0].metric("Watchlist stocks", len(available_symbols))
    data_cols[1].metric("Selected stocks", len(selected_symbols))
    data_cols[2].metric("5m data ready", sum(symbol in cached_5m for symbol in selected_symbols))
    data_cols[3].metric("15m data ready", sum(symbol in cached_15m for symbol in selected_symbols))
    if missing:
        st.warning(f"{len(missing)} selected stocks need historical 5m / 15m candles.")
        if selected_day < oldest_day:
            st.info("The selected date is outside Yahoo Finance's recent intraday download window. Only candles already stored in SQLite can be replayed.")
        elif st.button("⬇️ Download missing 5m + 15m candles", type="primary", use_container_width=True):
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
                            absent = []
                            if not rows_15m:
                                absent.append("15m")
                            if not rows_5m:
                                absent.append("5m")
                            errors.append(f"{symbol}: missing {'/'.join(absent)} data")
                except Exception as exc:
                    errors.append(f"{', '.join(batch)}: {exc}")
                done = min(offset + len(batch), len(missing))
                progress.progress(done / max(len(missing), 1), text=f"Processed {done}/{len(missing)} stocks")
            st.session_state[f"opening_close_test_download_{selected_day.isoformat()}"] = {"downloaded": downloaded_count, "errors": errors}
            st.rerun()
    report = st.session_state.get(f"opening_close_test_download_{selected_day.isoformat()}")
    if report:
        st.caption(f"Last download: {report['downloaded']} stocks received both timeframes.")
        if report["errors"]:
            with st.expander("Historical data warnings"):
                st.write("\n".join(report["errors"][:100]))

if not selected_symbols:
    st.info("Select at least one stock to start the replay.")
    st.stop()

with st.container(border=True):
    st.markdown("#### 3. Simulated market controls")
    clock_key = f"opening_close_test_clock_{selected_day.isoformat()}"
    if clock_key not in st.session_state:
        st.session_state[clock_key] = 555
    reset_col, step_col, end_col, clock_col = st.columns([1, 1.35, 1, 1.25])
    with reset_col:
        if st.button("↺ Reset 09:15", use_container_width=True, key=f"reset_{selected_day.isoformat()}"):
            st.session_state[clock_key] = 555
    with step_col:
        if st.button("▶ Next 5-minute candle", use_container_width=True, key=f"step_{selected_day.isoformat()}"):
            st.session_state[clock_key] = min(930, int(st.session_state[clock_key]) + 5)
    with end_col:
        if st.button("⏩ End session", use_container_width=True, key=f"end_{selected_day.isoformat()}"):
            st.session_state[clock_key] = 930
    with clock_col:
        st.metric("Simulated time", f"{int(st.session_state[clock_key]) // 60:02d}:{int(st.session_state[clock_key]) % 60:02d} IST")
    simulated_minute = st.slider(
        "Move the historical market clock",
        min_value=555,
        max_value=930,
        value=555,
        step=5,
        key=clock_key,
        help="Each step reveals one more completed 5-minute candle, as if the selected date were today.",
    )
    simulated_now = datetime.combine(selected_day, time(simulated_minute // 60, simulated_minute % 60), tzinfo=IST)
    st.progress((simulated_minute - 555) / (930 - 555), text=f"{selected_day:%A, %d %B %Y} · Simulated market time {simulated_now:%H:%M} IST")

st.markdown("#### Strategy rules")
rule_cols = st.columns(3)
rule_cols[0].metric("Reference", "First 15m close", "09:15–09:30")
rule_cols[1].metric("BUY confirmation", "5m candle CLOSE", "Strictly above reference")
rule_cols[2].metric("Dashboard filter", "2nd OR 3rd 15m", "Both fail → remove at 10:00")
st.caption("A wick above the reference does not trigger a BUY. Only a completed 5-minute candle close above the first 15-minute candle close qualifies. At 10:00, the stock fails the retention filter only when both the 09:30 and 09:45 15-minute candles have closed at or below the reference.")

company_lookup = dict(zip(watch_frame["symbol"], watch_frame["company"]))
rows = []
results_by_symbol = {}
candle_audit = []
data_errors = []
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
    results_by_symbol[symbol] = result
    for candle in result.get("completed_5m_candles", []):
        candle_audit.append({
            "Symbol": symbol,
            "Time": candle["timestamp"].strftime("%H:%M"),
            "Open": candle["open"],
            "High": candle["high"],
            "Low": candle["low"],
            "Close": candle["close"],
            "Close above reference": candle["close"] > (result.get("first_15m_close") or float("inf")),
            "BUY trigger": bool(result.get("buy_candle_time") == candle["timestamp"]),
        })

if data_errors:
    st.warning("Missing historical candles: " + ", ".join(data_errors))
if not rows:
    st.info("No selected stock has both 5m and 15m historical candles cached. Download the missing data above.")
    st.stop()

buy_count = sum(bool(item.get("buy_candle_time")) for item in rows)
removed_count = sum(item["filter_status"] == "REMOVED" for item in rows)
retained_count = sum(item["filter_status"] == "RETAINED" for item in rows)
pending_count = sum(item["filter_status"] in {"PENDING", "WAITING_FOR_FIRST_15M", "INCOMPLETE_DATA"} for item in rows)

st.markdown("#### 4. Live-style replay dashboard")
metric_cols = st.columns(5)
metric_cols[0].metric("Stocks monitored", len(rows))
metric_cols[1].metric("BUY conditions", buy_count)
metric_cols[2].metric("Retained", retained_count)
metric_cols[3].metric("Removed", removed_count)
metric_cols[4].metric("Waiting / data", pending_count)

result_frame = pd.DataFrame([{
    "Symbol": item["symbol"],
    "Company": item["company"],
    "First 15m close": item.get("first_15m_close"),
    "2nd 15m close": item.get("second_15m_close"),
    "3rd 15m close": item.get("third_15m_close"),
    "5m BUY time": item.get("buy_candle_time").strftime("%H:%M") if item.get("buy_candle_time") else "—",
    "5m BUY close": item.get("buy_candle_close"),
    "15m filter": item["filter_status"],
    "Replay status": item["status"],
} for item in rows])

status_filter = st.segmented_control(
    "Show stocks",
    options=["All", "BUY condition", "Retained", "Removed", "Waiting"],
    default="All",
    key=f"opening_close_status_filter_{selected_day.isoformat()}",
)
filtered_frame = result_frame.copy()
if status_filter == "BUY condition":
    filtered_frame = filtered_frame[filtered_frame["Replay status"] == "BUY CONDITION MET"]
elif status_filter in {"Retained", "Removed"}:
    filtered_frame = filtered_frame[filtered_frame["15m filter"] == status_filter.upper()]
elif status_filter == "Waiting":
    filtered_frame = filtered_frame[filtered_frame["15m filter"].isin(["PENDING", "WAITING_FOR_FIRST_15M", "INCOMPLETE_DATA"])]

st.dataframe(
    filtered_frame,
    use_container_width=True,
    hide_index=True,
    height=310,
    column_config={
        "First 15m close": st.column_config.NumberColumn(format="₹%.2f"),
        "2nd 15m close": st.column_config.NumberColumn(format="₹%.2f"),
        "3rd 15m close": st.column_config.NumberColumn(format="₹%.2f"),
        "5m BUY close": st.column_config.NumberColumn(format="₹%.2f"),
    },
)
st.download_button(
    "⬇️ Export replay results",
    result_frame.to_csv(index=False).encode("utf-8"),
    f"opening_close_break_test_{selected_day.isoformat()}_{simulated_minute}.csv",
    "text/csv",
)

st.markdown("#### 5. Stock chart · candle-by-candle inspection")
chartable_symbols = [item["symbol"] for item in rows]
chart_col, timeframe_col = st.columns([2, 1])
with chart_col:
    chart_symbol = st.selectbox(
        "Select stock chart",
        options=chartable_symbols,
        format_func=lambda symbol: f"{symbol} · {results_by_symbol[symbol]['status']}",
        key=f"opening_close_chart_symbol_{selected_day.isoformat()}",
    )
with timeframe_col:
    chart_timeframe = st.segmented_control(
        "Chart timeframe",
        options=["5m", "15m"],
        default="5m",
        key=f"opening_close_chart_tf_{selected_day.isoformat()}",
    )

selected_result = results_by_symbol[chart_symbol]
chart_5m = selected_result["completed_5m_candles"]
raw_15m = get_historical_15m_candles(chart_symbol, selected_day, SOURCE)
chart_15m = []
for item in raw_15m:
    stamp = item.get("timestamp")
    stamp = pd.Timestamp(stamp)
    stamp = stamp.tz_localize(IST) if stamp.tzinfo is None else stamp.tz_convert(IST)
    if stamp.date() == selected_day and stamp + pd.Timedelta(minutes=15) <= pd.Timestamp(simulated_now):
        chart_15m.append({
            "timestamp": stamp,
            "open": float(item["open"]),
            "high": float(item["high"]),
            "low": float(item["low"]),
            "close": float(item["close"]),
            "volume": int(float(item.get("volume", 0) or 0)),
        })
chart_rows = chart_5m if chart_timeframe == "5m" else chart_15m
chart_frame = pd.DataFrame(chart_rows)
# Define confirmation values before chart rendering so the detail metrics also work
# when the selected timeframe has no completed candles at the simulated time.
buy_time = selected_result.get("buy_candle_time")
buy_close = selected_result.get("buy_candle_close")
if chart_frame.empty:
    st.info("No completed candles are visible for this stock at the selected replay time. Advance the simulated clock.")
else:
    first_close = selected_result.get("first_15m_close")
    first_start = pd.Timestamp(datetime.combine(selected_day, time(9, 15), tzinfo=IST))
    chart_frame["timestamp"] = pd.to_datetime(chart_frame["timestamp"])
    if chart_frame["timestamp"].dt.tz is None:
        chart_frame["timestamp"] = chart_frame["timestamp"].dt.tz_localize(IST)
    else:
        chart_frame["timestamp"] = chart_frame["timestamp"].dt.tz_convert(IST)
    volume_colors = ["#16a34a" if close >= open_price else "#ef4444" for open_price, close in zip(chart_frame["open"], chart_frame["close"])]
    figure = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.025, row_heights=[0.80, 0.20])
    figure.add_trace(go.Candlestick(
        x=chart_frame["timestamp"], open=chart_frame["open"], high=chart_frame["high"],
        low=chart_frame["low"], close=chart_frame["close"], name=f"{chart_timeframe} candles",
        increasing_line_color="#16a34a", decreasing_line_color="#ef4444",
        increasing_fillcolor="#16a34a", decreasing_fillcolor="#ef4444",
        hovertemplate="<b>%{x|%d %b %H:%M} IST</b><br>O ₹%{open:.2f}<br>H ₹%{high:.2f}<br>L ₹%{low:.2f}<br>C ₹%{close:.2f}<extra></extra>",
    ), row=1, col=1)
    figure.add_trace(go.Bar(
        x=chart_frame["timestamp"], y=chart_frame.get("volume", pd.Series([0] * len(chart_frame))),
        marker_color=volume_colors, name="Volume", opacity=0.65,
        hovertemplate="%{x|%H:%M} IST<br>Volume %{y:,.0f}<extra></extra>",
    ), row=2, col=1)
    if first_close is not None:
        figure.add_hline(
            y=float(first_close), line={"color": "#f59e0b", "width": 2, "dash": "dash"},
            annotation_text=f"FIRST 15M CLOSE · ₹{float(first_close):.2f}",
            annotation_position="top left", annotation_font={"color": "#fbbf24", "size": 11},
            row=1, col=1,
        )
        figure.add_vrect(
            x0=first_start, x1=first_start + pd.Timedelta(minutes=15),
            fillcolor="#3b82f6", opacity=0.12, line_width=0,
            annotation_text="Reference 15m", annotation_position="top left",
            annotation_font={"color": "#93c5fd", "size": 10}, row=1, col=1,
        )
    if buy_time is not None and buy_close is not None:
        figure.add_trace(go.Scatter(
            x=[buy_time], y=[buy_close], mode="markers+text",
            marker={"symbol": "triangle-up", "size": 16, "color": "#22c55e", "line": {"color": "#dcfce7", "width": 1}},
            text=["5m BUY"], textposition="top center",
            textfont={"color": "#86efac", "size": 11}, name="5m close confirmation",
            hovertemplate="BUY confirmation<br>%{x|%H:%M} IST<br>Close ₹%{y:.2f}<extra></extra>",
        ), row=1, col=1)
    figure.update_layout(
        height=650, template="plotly_dark", paper_bgcolor="#0b1220", plot_bgcolor="#0f172a",
        margin={"l": 12, "r": 22, "t": 42, "b": 18}, hovermode="x unified",
        legend={"orientation": "h", "y": 1.02, "x": 0.01},
        xaxis_rangeslider_visible=False, dragmode="pan",
        uirevision=f"{chart_symbol}-{selected_day}-{chart_timeframe}-{simulated_minute}",
    )
    figure.update_xaxes(showgrid=True, gridcolor="rgba(148,163,184,0.10)", tickformat="%H:%M", rangeslider_visible=False)
    figure.update_xaxes(title_text="Time (IST)", row=2, col=1)
    figure.update_yaxes(title_text="Price (₹)", side="right", showgrid=True, gridcolor="rgba(148,163,184,0.12)", tickformat=",.2f", row=1, col=1)
    figure.update_yaxes(title_text="Volume", side="right", showgrid=True, gridcolor="rgba(148,163,184,0.10)", row=2, col=1)
    st.plotly_chart(figure, use_container_width=True, config={
        "scrollZoom": True, "displaylogo": False, "displayModeBar": True,
        "responsive": True, "doubleClick": "reset",
        "modeBarButtonsToRemove": ["select2d", "lasso2d"],
        "modeBarButtonsToAdd": ["drawline", "drawrect", "eraseshape"],
    })

detail_cols = st.columns(4)
detail_cols[0].metric("First 15m close", f"₹{selected_result['first_15m_close']:.2f}" if selected_result.get("first_15m_close") is not None else "Waiting")
detail_cols[1].metric("2nd 15m close", f"₹{selected_result['second_15m_close']:.2f}" if selected_result.get("second_15m_close") is not None else "Pending")
detail_cols[2].metric("3rd 15m close", f"₹{selected_result['third_15m_close']:.2f}" if selected_result.get("third_15m_close") is not None else "Pending")
detail_cols[3].metric("5m confirmation", f"₹{buy_close:.2f}" if buy_close is not None else "Not triggered")

with st.expander("Completed 5-minute candle audit", expanded=False):
    audit_frame = pd.DataFrame([item for item in candle_audit if item["Symbol"] == chart_symbol])
    if not audit_frame.empty:
        st.dataframe(audit_frame, use_container_width=True, hide_index=True)
    else:
        st.caption("No completed 5-minute candles are visible at this simulated time.")

st.warning("TEST MODE ONLY · Historical replay sends no Telegram alerts, places no broker orders, and does not remove or edit the saved dashboard watchlist.")
