import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import get_available_dates, get_scan_history, get_watchlist, get_fib_alerts, get_app_setting, set_app_setting, init_db, save_scan, get_local_model_enabled, set_local_model_enabled
from constant import angelone_configured, telegram_configured, get_telegram_configuration_error
from telegram_alerts import send_telegram_test_message, send_fib_alert_photo
from fib_chart import create_telegram_test_chart
from fib_monitor import monitor_fibonacci_watchlist
from opening_range_monitor import monitor_opening_range_watchlist
from fib_strategy import calculate_fib_levels
from stock_chart import build_stock_chart, fetch_selected_stock_candles
from scanner import MAX_PRICE, MIN_PRICE, scan_nifty500
from global_settings import get_global_settings
from scheduler import start_scheduler
from reversal_ai import (get_active_reversal_provider, get_provider_models, resolve_provider_model, get_nvidia_analysis_enabled, SUPPORTED_PROVIDERS, PROVIDER_SETTING_KEY)

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="NSE Opening Momentum", page_icon="📈", layout="wide")

st.markdown("""
<style>
.stApp{background:#0b1120}
[data-testid="stSidebar"]{background:#111a2e}
.hero{padding:25px 28px;border:1px solid #263653;border-radius:18px;background:linear-gradient(120deg,#14243d,#101827);margin-bottom:18px}
.hero h1{margin:0;color:#f4f7fb;font-size:30px}
.hero p{color:#9fb0c8;margin:8px 0 0}
div.stButton>button[kind="primary"]{background:#16a36a;border-color:#16a36a}
</style>
""", unsafe_allow_html=True)

init_db()
scheduler = start_scheduler()
now = datetime.now(IST)
today = now.date()
global_settings = get_global_settings()
selected_timeframe = global_settings["timeframe"]
selected_minutes = global_settings["timeframe_minutes"]
min_gain_pct = global_settings["min_gain_pct"]
max_gain_pct = global_settings["max_gain_pct"]
gain_mode = global_settings["gain_mode"]

with st.sidebar:
    st.markdown("## 📈 NSE Momentum")
    st.caption(f"Nifty 500 · EQ series · Opening {selected_timeframe} scanner")
    st.divider()
    st.markdown("**Strategy rules**")
    st.write(f"• Opening candle starts 09:15 IST · timeframe: {selected_timeframe}")
    st.write(f"• Gain method: {'Low-to-High' if gain_mode == 'low_high' else 'Open-to-Close'}")
    st.write(f"• Gain filter: {min_gain_pct:.1f}%–{max_gain_pct:.1f}%")
    st.write("• Opening-candle close price: ₹100–₹3,000")
    st.write("• Auto scan: after the selected opening candle closes")
    st.divider()
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")
    st.caption("Scheduler running" if scheduler.running else "Scheduler stopped")
    st.caption(f"Opening scan: Yahoo Finance · {selected_timeframe}")
    st.caption("Angel One: configured" if angelone_configured() else "Angel One: credentials missing")
    telegram_error = get_telegram_configuration_error()
    st.caption("Telegram: configured" if telegram_error is None else "Telegram: needs configuration")

    st.divider()
    st.markdown("**🧠 Independent bullish pullback AI**")
    selected_provider = st.selectbox(
        "Active provider for Live + Historical Replay",
        options=list(SUPPORTED_PROVIDERS),
        index=list(SUPPORTED_PROVIDERS).index(get_active_reversal_provider()),
        key="global_reversal_ai_provider",
        help="Changing this setting immediately switches both live reversal detection and Historical Market Replay. OxionAI remains available as a separate choice.",
    )
    if selected_provider != get_active_reversal_provider():
        set_app_setting(PROVIDER_SETTING_KEY, selected_provider)
        st.rerun()
    nvidia_analysis_enabled = st.toggle(
        "Enable NVIDIA AI analysis",
        value=get_nvidia_analysis_enabled(),
        key="nvidia_ai_analysis_enabled",
        help="OFF stops new NVIDIA analysis and chat requests in Live Detection and Historical Replay. It does not stop scanning, Telegram, or local ML training. Any request already running may finish."
    )
    if nvidia_analysis_enabled != get_nvidia_analysis_enabled():
        set_app_setting("nvidia_ai_analysis_enabled", "1" if nvidia_analysis_enabled else "0")
    st.caption("NVIDIA analysis: " + ("ON · NVIDIA requests enabled" if nvidia_analysis_enabled else "OFF · NVIDIA requests blocked"))
    if not nvidia_analysis_enabled and selected_provider == "NVIDIA":
        st.info("NVIDIA AI is OFF. Stock scanning continues without NVIDIA analysis.")
    if st.button(f"🔌 Test {selected_provider} connection", use_container_width=True):
        try:
            available_models = get_provider_models(selected_provider)
            active_model = resolve_provider_model(selected_provider)
            st.success(f"{selected_provider} connected · {active_model} · {len(available_models)} available models")
        except Exception as exc:
            st.error(f"{selected_provider} connection failed: {exc}")
    st.caption("NVIDIA Nemotron is the default external model. The selected provider independently analyses eligible stocks using raw OHLCV candles; outputs from Strategies 1–4 are excluded. The same external AI is used in Live Detection and Historical Replay.")

    local_model_enabled = st.toggle(
        "Enable local ML model for signal analysis",
        value=get_local_model_enabled(),
        key="local_model_inference_enabled",
        help="ON: attach the trained local model's advisory prediction alongside the external AI. OFF: skip local-model inference completely. Model training, importing, exporting and verified-outcome collection remain available either way.",
    )
    if local_model_enabled != get_local_model_enabled():
        set_local_model_enabled(local_model_enabled)
    st.caption(
        "Local ML inference: " + ("ON · external AI + local model" if local_model_enabled else "OFF · external AI only")
        + ". Turning this OFF never disables Model Lab training."
    )

    if telegram_error:
        with st.expander("Telegram configuration help"):
            st.error(telegram_error)
            st.caption(
                "For Kite-compatible setup, add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID "
                "as root-level Streamlit Secrets. The token may be Base64-encoded. "
                "Alternatively use [telegram].bot_token_base64 and [telegram].chat_id."
            )
    if st.button("📨 Send Telegram Test", use_container_width=True):
        try:
            send_telegram_test_message()
            test_chart = create_telegram_test_chart()
            send_fib_alert_photo(
                test_chart,
                "🧪 <b>NEW-15 TELEGRAM PHOTO TEST</b>\n"
                "✅ <b>Photo upload:</b> Successful\n"
                "📊 <b>Chart:</b> Sample 15-minute candles with volume and Fibonacci levels\n"
                "⚠️ <b>Note:</b> This is a test image, not a live market signal."
            )
            st.success("Telegram test message and sample chart image delivered successfully.")
        except Exception as exc:
            st.error(f"Telegram test failed: {exc}")

st.markdown("""
<div class="hero">
<h1>Opening Momentum Scanner</h1>
<p>Select any trading date to fetch its opening momentum stocks or review saved results.</p>
</div>
""", unsafe_allow_html=True)

st.markdown("### Global opening-candle settings")
st.info(f"Active settings: {selected_timeframe} candle · gain {min_gain_pct:.1f}%–{max_gain_pct:.1f}%. Change these in the Global Settings page.")

c1,c2,c3,c4 = st.columns(4)
c1.metric("Universe","Nifty 500 EQ")
c2.metric(f"{selected_timeframe} gain",f"{min_gain_pct:.1f}%–{max_gain_pct:.1f}%")
c3.metric("Price range",f"₹{MIN_PRICE:,.0f}–₹{MAX_PRICE:,.0f}")
market_open = now.weekday()<5 and time(9,15)<=now.time()<=time(15,30)
c4.metric("Market session","Open" if market_open else "Outside hours")

st.markdown("### Choose trading date")
date_col, action_col = st.columns([1,2])
with date_col:
    selected_date = st.date_input(
        "Trading date",
        value=today,
        max_value=today,
        help="Choose a date within Yahoo Finance's recent intraday history window."
    )
with action_col:
    st.write("")
    st.write("")
    fetch = st.button("⚡ Fetch Selected Date",type="primary",use_container_width=True)

saved_dates = get_available_dates()
selected_rows = get_watchlist(selected_date.isoformat())

if fetch:
    if selected_date.weekday() >= 5:
        st.warning("The selected date is a weekend. Choose an NSE trading day.")
    elif selected_date == today and now.time() < (datetime.combine(today, time(9,15)) + timedelta(minutes=selected_minutes)).time():
        st.warning("Today's selected opening candle is not complete yet.")
    else:
        progress = st.progress(0,text="Preparing Nifty 500 EQ scan")
        status = st.empty()
        def update(done,total):
            pct = min(int(done/total*100),100) if total else 0
            progress.progress(pct,text=f"Scanning Nifty 500 EQ: {done}/{total}")
            status.caption(f"{pct}% complete")
        try:
            with st.spinner(f"Fetching opening candle data for {selected_date:%d %b %Y}..."):
                selected,scanned = scan_nifty500(selected_date,update)
            save_scan(
                selected,scanned,"date_fetch",
                message=f"Date-specific fetch · timeframe: {selected_timeframe} · gain: {min_gain_pct:.2f}%–{max_gain_pct:.2f}% · method: {gain_mode}",
                trade_date=selected_date
            )
            st.success(f"{selected_date:%d %b %Y}: checked {scanned} EQ stocks and found {len(selected)} qualifying stocks.")
            st.rerun()
        except Exception as exc:
            save_scan(
                [],0,"date_fetch",status="error",message=str(exc),
                trade_date=selected_date
            )
            st.error(f"Fetch failed: {exc}")

st.markdown(f"### Watchlist for {selected_date:%A, %d %B %Y}")
selected_rows = get_watchlist(selected_date.isoformat())
saved_watchlist = [dict(row) for row in selected_rows]
saved_modes = {str(row.get("gain_mode") or "open_close") for row in saved_watchlist}
saved_timeframes = {str(row.get("analysis_timeframe") or "15m") for row in saved_watchlist}
saved_gain_ranges = {
    (round(float(row.get("min_gain_pct", 3.0)), 4), round(float(row.get("max_gain_pct", 9.0)), 4))
    for row in saved_watchlist
}
if saved_timeframes and (saved_timeframes != {selected_timeframe} or saved_gain_ranges != {(round(min_gain_pct, 4), round(max_gain_pct, 4))}):
    st.warning("The saved watchlist was created with different global timeframe or gain settings. Fetch this date again before relying on its results.")
    selected_rows = []
elif saved_modes and saved_modes != {gain_mode}:
    st.warning(
        f"The saved watchlist was generated using {', '.join(sorted(saved_modes))}. "
        f"You selected {gain_mode}. Fetch this date again to replace the old list with stocks that qualify under the selected calculation."
    )
    selected_rows = []

if selected_rows:
    frame = pd.DataFrame([dict(row) for row in selected_rows])
    symbols = frame["symbol"].astype(str).tolist()
    selection_key = f"watchlist_table_{selected_date.isoformat()}"

    gain_values = pd.to_numeric(frame["gain_pct"], errors="coerce")
    avg_gain = float(gain_values.mean()) if gain_values.notna().any() else 0.0
    best_row = frame.loc[gain_values.idxmax()] if gain_values.notna().any() else frame.iloc[0]
    total_volume = int(pd.to_numeric(frame["volume"], errors="coerce").fillna(0).sum())
    st.success(f"**{len(frame)} stocks qualified** under the active {selected_timeframe} opening-candle rules.")
    summary_cols = st.columns(4)
    summary_cols[0].metric("Qualified stocks", f"{len(frame)}")
    summary_cols[1].metric("Average opening gain", f"{avg_gain:.2f}%")
    summary_cols[2].metric("Top gainer", f"{best_row['symbol']} · {float(best_row['gain_pct']):.2f}%")
    summary_cols[3].metric("Combined volume", f"{total_volume:,}")

    # The table selection controls the stock chart. Keep the first stock selected initially.
    selected_symbol = st.session_state.get("dashboard_selected_symbol")
    if selected_symbol not in symbols:
        selected_symbol = symbols[0]

    detail = frame.loc[frame["symbol"] == selected_symbol].iloc[0]

    st.markdown(f"#### 📌 {selected_symbol} · {detail['company']}")
    st.caption(f"Opening-candle snapshot · {selected_timeframe} · {str(detail['candle_time'])[:16]}")
    d1,d2,d3,d4 = st.columns(4)
    d1.metric("Opening gain",f"{float(detail['gain_pct']):.2f}%")
    d2.metric("Opening close",f"₹{float(detail['close']):,.2f}")
    d3.metric("Candle volume",f"{int(detail['volume']):,}")
    d4.metric("Price range",f"₹{float(detail['low']):,.2f} – ₹{float(detail['high']):,.2f}")
    with st.expander("View opening candle OHLC details"):
        o1,o2,o3,o4 = st.columns(4)
        o1.metric("Open",f"₹{float(detail['open']):,.2f}")
        o2.metric("High",f"₹{float(detail['high']):,.2f}")
        o3.metric("Low",f"₹{float(detail['low']):,.2f}")
        o4.metric("Close",f"₹{float(detail['close']):,.2f}")

    fib_levels = calculate_fib_levels(detail["low"], detail["high"])
    st.markdown("#### Opening-candle Fibonacci support levels")
    f1,f2,f3 = st.columns(3)
    f1.metric("0.500",f"₹{fib_levels[0.50]:.2f}")
    f2.metric("0.618",f"₹{fib_levels[0.618]:.2f}")
    f3.metric("0.786",f"₹{fib_levels[0.786]:.2f}")

    st.markdown(f"#### {selected_symbol} · {selected_timeframe} candlestick chart")
    @st.cache_data(ttl=300, show_spinner=False)
    def load_selected_chart(symbol, trade_date_text, timeframe):
        return fetch_selected_stock_candles(symbol, date.fromisoformat(trade_date_text), timeframe)

    try:
        with st.spinner(f"Loading {selected_symbol} {selected_timeframe} candles..."):
            chart_frame, chart_source = load_selected_chart(selected_symbol, selected_date.isoformat(), selected_timeframe)
        if chart_frame.empty:
            st.warning("No chart candles are available for this stock and date from the configured data source.")
        else:
            st.caption(f"Chart data: {chart_source} · {len(chart_frame)} candles · {selected_timeframe} timeframe")
            chart_view = chart_frame.copy()
            first_candle_time = pd.Timestamp(chart_view["timestamp"].iloc[0]).strftime("%H:%M")
            last_candle_time = pd.Timestamp(chart_view["timestamp"].iloc[-1]).strftime("%H:%M")
            st.caption(
                f"Full session displayed · first candle: {first_candle_time} IST · "
                f"last candle: {last_candle_time} IST · {len(chart_view)} candles"
            )
            opening_ranges = []
            if global_settings.get("strategy_5_enabled", True):
                for range_timeframe, range_label in (("15m", "15M"), ("1h", "1H")):
                    range_frame, _ = load_selected_chart(selected_symbol, selected_date.isoformat(), range_timeframe)
                    if range_frame is None or range_frame.empty:
                        continue
                    first_range = range_frame[
                        pd.to_datetime(range_frame["timestamp"]).dt.tz_convert(IST).dt.strftime("%H:%M") == "09:15"
                    ]
                    if first_range.empty:
                        continue
                    first_bar = first_range.iloc[0]
                    opening_ranges.append({
                        "label": range_label,
                        "high": float(first_bar["high"]),
                        "low": float(first_bar["low"]),
                    })
            chart_figure = build_stock_chart(
                chart_view,
                selected_symbol,
                selected_date,
                float(detail["low"]),
                float(detail["high"]),
                selected_timeframe,
                opening_ranges=opening_ranges,
            )
            st.plotly_chart(
                chart_figure,
                use_container_width=True,
                config={
                    "scrollZoom": True,
                    "displaylogo": False,
                    "displayModeBar": True,
                    "responsive": True,
                    "doubleClick": "reset",
                    "modeBarButtonsToRemove": ["select2d", "lasso2d"],
                    "modeBarButtonsToAdd": ["drawline", "drawrect", "eraseshape"],
                }
            )
    except Exception as chart_error:
        st.error(f"Could not load the selected-stock chart: {chart_error}")

    st.divider()
    st.markdown("#### 📋 Stock selector")
    st.caption("Search or sort the qualifying stocks, then select one row. The chart above will update to that stock.")
    selector_view = frame[[
        "symbol","company","close","gain_pct","volume","candle_time"
    ]].copy()
    selector_view.columns = [
        "Symbol","Company","Close (₹)","Opening gain %","Volume","Candle time"
    ]
    filter_col, sort_col = st.columns([2,1])
    with filter_col:
        stock_search = st.text_input(
            "Find a stock",
            placeholder="Type symbol or company name…",
            key=f"dashboard_stock_search_{selected_date.isoformat()}",
        ).strip().lower()
    with sort_col:
        stock_sort = st.selectbox(
            "Sort stocks by",
            ["Highest gain","Highest volume","Symbol A–Z"],
            key=f"dashboard_stock_sort_{selected_date.isoformat()}",
        )
    if stock_search:
        matches = (
            selector_view["Symbol"].astype(str).str.lower().str.contains(stock_search, na=False)
            | selector_view["Company"].astype(str).str.lower().str.contains(stock_search, na=False)
        )
        selector_view = selector_view.loc[matches]
    if stock_sort == "Highest gain":
        selector_view = selector_view.sort_values("Opening gain %", ascending=False)
    elif stock_sort == "Highest volume":
        selector_view = selector_view.sort_values("Volume", ascending=False)
    else:
        selector_view = selector_view.sort_values("Symbol", ascending=True)
    selector_view = selector_view.reset_index(drop=True)
    st.caption(f"Showing {len(selector_view)} of {len(frame)} qualifying stocks.")
    selection_event = st.dataframe(
        selector_view,
        use_container_width=True,
        hide_index=True,
        height=min(420, 38 + 36 * max(1, len(selector_view))),
        on_select="rerun",
        selection_mode="single-row",
        key=selection_key,
        column_config={
            "Symbol":st.column_config.TextColumn("Symbol"),
            "Company":st.column_config.TextColumn("Company"),
            "Close (₹)":st.column_config.NumberColumn("Close (₹)",format="₹%.2f"),
            "Opening gain %":st.column_config.NumberColumn("Opening gain %",format="%.2f%%"),
            "Volume":st.column_config.NumberColumn("Volume",format="%d"),
            "Candle time":st.column_config.TextColumn("Candle time"),
        }
    )

    selected_indices = selection_event.selection.rows
    selected_row_index = selected_indices[0] if selected_indices else None
    if (
        selected_row_index is not None
        and not selector_view.empty
        and 0 <= selected_row_index < len(selector_view)
    ):
        new_symbol = str(selector_view.iloc[selected_row_index]["Symbol"])
        if new_symbol in symbols and new_symbol != st.session_state.get("dashboard_selected_symbol"):
            st.session_state["dashboard_selected_symbol"] = new_symbol
            st.rerun()
    elif st.session_state.get("dashboard_selected_symbol") not in symbols:
        st.session_state["dashboard_selected_symbol"] = symbols[0]

    csv = frame.to_csv(index=False).encode("utf-8")
    st.download_button(
        "⬇️ Download selected-date watchlist CSV",
        csv,
        f"nifty500_watchlist_{selected_date.isoformat()}.csv",
        "text/csv"
    )

else:
    st.info("No saved qualifying stocks for this date yet. Select the date and click Fetch Selected Date to retrieve its data.")

st.markdown("### Strategy 1 · 15-minute opening-range breakout")
st.caption("First 15m candle bullish → second 15m candle closes inside the first range with a lower wick → buy alert when a completed 5m candle in the 09:45–10:00 third candle trades above the second candle high.")
opening_col, opening_help = st.columns([1, 2])
with opening_col:
    run_opening_monitor = st.button("🚀 Check Opening-Range Breakout", use_container_width=True)
with opening_help:
    st.info("Automatic checks run every 60 seconds from 9:46 to 10:05 AM IST. One alert per stock per day. Alert-only; no orders are placed.")

if run_opening_monitor:
    if selected_date != today:
        st.warning("Live opening-range monitoring is available only for today's saved opening watchlist.")
    elif not angelone_configured():
        st.error("Add Angel One credentials to Streamlit secrets before running the monitor.")
    elif not telegram_configured():
        st.error("Add Telegram bot token and chat ID to Streamlit secrets before running alerts.")
    elif now.weekday() >= 5 or now.time() < time(9,46) or now.time() > time(10,5):
        st.warning("Run the opening-range monitor between 9:46 AM and 10:05 AM IST.")
    else:
        try:
            with st.spinner("Checking completed 5-minute candles for the opening-range breakout..."):
                opening_result = monitor_opening_range_watchlist(selected_date)
            st.success(
                f"Checked {opening_result['checked']}/{opening_result['stocks']} stocks · "
                f"BUY alerts sent: {opening_result['alerts_sent']}."
            )
            if opening_result["missing_tokens"]:
                st.warning("Instrument tokens missing: " + ", ".join(opening_result["missing_tokens"]))
            if opening_result["errors"]:
                st.error("Monitor errors: " + " | ".join(opening_result["errors"][:8]))
            st.rerun()
        except Exception as exc:
            st.error(f"Opening-range monitor failed: {exc}")

st.markdown("### Fibonacci sweep monitor")
st.caption("A Fibonacci touch alone is not a BUY. The previous 15m candle must not sweep a level; the next candle must sweep and reclaim a Fib level; the third must close above the first candle's high; and the fourth must close bullish above the third.")
monitor_col, monitor_help = st.columns([1,2])
with monitor_col:
    run_monitor = st.button("🔎 Run Fibonacci Check Now", use_container_width=True)
with monitor_help:
    st.info("Automatic checks: 09:46, then every 15 minutes through 15:31 IST. BUY confirmation follows the exact A/B/C/D sequence on completed 15m candles: A no Fib sweep, B Fib sweep and reclaim, C closes above A's high, D closes bullish above C's close. Entry is D's close; stop reference is B's low.")

if run_monitor:
    if selected_date != today:
        st.warning("Live Fibonacci monitoring is available only for today's saved opening watchlist.")
    elif not angelone_configured():
        st.error("Add Angel One credentials to Streamlit secrets before running the live monitor.")
    elif not telegram_configured():
        st.error("Add Telegram bot token and chat ID to Streamlit secrets before running alerts.")
    elif now.time() < time(9,46) or now.time() > time(15,31):
        st.warning("Run the monitor between 9:46 AM and 3:31 PM IST.")
    else:
        try:
            with st.spinner("Checking for Fibonacci sweeps and confirmed 15-minute bullish reversals..."):
                monitor_result = monitor_fibonacci_watchlist(selected_date)
            st.success(
                f"Checked {monitor_result['checked']}/{monitor_result['stocks']} selected stocks. "
                f"Pending sweep setups: {monitor_result.get('pending_sweeps', 0)} · "
                f"Confirmed BUY alerts sent: {monitor_result['alerts_sent']}."
            )
            if monitor_result["missing_tokens"]:
                st.warning("Instrument tokens missing: " + ", ".join(monitor_result["missing_tokens"]))
            if monitor_result["errors"]:
                st.error("Monitor errors: " + " | ".join(monitor_result["errors"][:8]))
            st.rerun()
        except Exception as exc:
            st.error(f"Fibonacci monitor failed: {exc}")

st.markdown(f"### Fibonacci alerts for {selected_date:%d %b %Y}")
alert_rows = get_fib_alerts(selected_date.isoformat())
if alert_rows:
    alert_frame = pd.DataFrame([dict(row) for row in alert_rows])
    alert_view = alert_frame[[
        "symbol","company","fib_ratio","fib_price","sweep_time","sweep_low",
        "sweep_close","swept_levels","candle_time","signal_price",
        "candle_low","candle_close","status","telegram_message_id","telegram_chat_id","error"
    ]].copy()
    alert_view.columns = [
        "Symbol","Company","Actual swept Fib","Fib price (₹)","B sweep candle",
        "B sweep low (₹)","B sweep close (₹)","All swept levels",
        "D confirmation candle","BUY reference (₹)","D candle low (₹)",
        "D candle close (₹)","Telegram status","Telegram message ID",
        "Delivered chat ID","Delivery error"
    ]
    st.dataframe(alert_view,use_container_width=True,hide_index=True)
    st.download_button(
        "⬇️ Download Fibonacci alert audit CSV",
        alert_view.to_csv(index=False).encode("utf-8"),
        f"fibonacci_alert_audit_{selected_date.isoformat()}.csv",
        "text/csv"
    )
else:
    st.caption("No Fibonacci sweep alerts recorded for this date yet.")



st.markdown("### Strategy 3 · Bullish reversal")
st.caption("Independent bullish-only reversal: after the first three completed 15-minute candles, keep watching the session. The first later bullish candle that closes above the 09:15 candle high triggers one BUY alert. No Fibonacci sweep is required.")
s3_col, s3_help = st.columns([1, 2])
with s3_col:
    run_s3_monitor = st.button("🟢 Check Bullish Reversal (Strategy 3)", use_container_width=True)
with s3_help:
    st.info("Uses today's saved opening watchlist and the same 3%–9% first-candle gain filter. Checks completed 15-minute candles from the third candle onward; one alert per stock per day.")
if run_s3_monitor:
    if selected_date != today:
        st.warning("Live Strategy 3 monitoring is available only for today's saved opening watchlist.")
    elif not angelone_configured():
        st.error("Add Angel One credentials to Streamlit secrets before running the live monitor.")
    elif not telegram_configured():
        st.error("Add Telegram bot token and chat ID to Streamlit secrets before running alerts.")
    elif now.weekday() >= 5 or now.time() < time(10, 0) or now.time() > time(15, 31):
        st.warning("Run Strategy 3 between 10:00 AM and 3:31 PM IST.")
    else:
        try:
            from bullish_reversal_monitor import monitor_bullish_reversal_watchlist
            with st.spinner("Checking completed 15-minute candles for bullish reversals..."):
                s3_result = monitor_bullish_reversal_watchlist(selected_date)
            st.success(f"Checked {s3_result['checked']}/{s3_result['stocks']} stocks · Strategy 3 BUY alerts sent: {s3_result['alerts_sent']}.")
            if s3_result["missing_tokens"]:
                st.warning("Instrument tokens missing: " + ", ".join(s3_result["missing_tokens"]))
            if s3_result["errors"]:
                st.error("Strategy 3 monitor errors: " + " | ".join(s3_result["errors"][:8]))
            st.rerun()
        except Exception as exc:
            st.error(f"Strategy 3 monitor failed: {exc}")


st.markdown("### Strategy 4 · Box Range breakout + retest")
st.caption("Only stocks passing the 09:15–09:30 3%–9% eligibility gate are evaluated. Strategy 4 requires a 3–6 candle consolidation with at least two upper and two lower boundary touches, a bullish close above the box high, then a bullish retest that holds and closes back above the box high. Breakout-only signals are ignored.")
s4_col, s4_help = st.columns([1, 2])
with s4_col:
    run_s4_monitor = st.button("📦 Check Box Range (Strategy 4)", use_container_width=True)
with s4_help:
    st.info("Automatic checks run on completed 15-minute candles through the session. One Strategy 4 alert per stock per day. Telegram alert-only; no orders are placed.")
if run_s4_monitor:
    if selected_date != today:
        st.warning("Live Strategy 4 monitoring is available only for today's saved opening watchlist.")
    elif not angelone_configured():
        st.error("Add Angel One credentials to Streamlit secrets before running the monitor.")
    elif not telegram_configured():
        st.error("Add Telegram bot token and chat ID to Streamlit secrets before running alerts.")
    elif now.weekday() >= 5 or now.time() < time(9, 46) or now.time() > time(15, 31):
        st.warning("Run Strategy 4 between 9:46 AM and 3:31 PM IST.")
    else:
        try:
            from box_range_monitor import monitor_box_range_watchlist
            with st.spinner("Checking eligible stocks for a confirmed box breakout and bullish retest..."):
                s4_result = monitor_box_range_watchlist(selected_date)
            st.success(
                f"Checked {s4_result['checked']}/{s4_result['stocks']} stocks · "
                f"Strategy 4 BUY alerts sent: {s4_result['alerts_sent']}."
            )
            if s4_result["missing_tokens"]:
                st.warning("Instrument tokens missing: " + ", ".join(s4_result["missing_tokens"]))
            if s4_result["errors"]:
                st.error("Strategy 4 monitor errors: " + " | ".join(s4_result["errors"][:8]))
            st.rerun()
        except Exception as exc:
            st.error(f"Strategy 4 monitor failed: {exc}")

st.markdown("### Scan activity")
runs = get_scan_history(20)
if runs:
    activity = pd.DataFrame([dict(row) for row in runs])
    activity = activity[["trade_date","started_at","source","scanned_count","selected_count","status","message"]]
    activity.columns = ["Trading date","Scan time","Trigger","Scanned","Selected","Status","Details"]
    st.dataframe(activity,use_container_width=True,hide_index=True)
else:
    st.caption("No scan attempts recorded yet.")

st.caption("Only Nifty 500 EQ series are scanned. Yahoo Finance intraday history is limited; older saved SQLite results remain viewable. Research watchlist only, not a buy recommendation.")
