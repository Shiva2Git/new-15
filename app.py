import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import get_available_dates, get_scan_history, get_watchlist, init_db, save_scan
from global_settings import get_global_settings
from scanner import MAX_PRICE, MIN_PRICE, scan_nifty500
from scheduler import start_scheduler
from stock_chart import build_stock_chart, fetch_selected_stock_candles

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
settings = get_global_settings()
timeframe = settings["timeframe"]
minutes = settings["timeframe_minutes"]
minimum = settings["min_gain_pct"]
maximum = settings["max_gain_pct"]
gain_mode = settings["gain_mode"]

with st.sidebar:
    st.markdown("## 📈 NSE Momentum")
    st.caption("Nifty 500 · EQ series")
    st.divider()
    st.markdown("**Opening scan settings**")
    st.write(f"• Timeframe: {timeframe}")
    st.write(f"• Gain: {minimum:.1f}%–{maximum:.1f}%")
    st.write(f"• Method: {'Low-to-High' if gain_mode == 'low_high' else 'Open-to-Close'}")
    st.write(f"• Price: ₹{MIN_PRICE:,.0f}–₹{MAX_PRICE:,.0f}")
    st.write(f"• Minimum 15m volume: {settings['min_opening_15m_volume']:,}")
    st.divider()
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")
    st.caption("Scheduler running" if scheduler.running else "Scheduler stopped")
    st.caption("Strategies are OFF by default. Enable them in Global Settings when required.")

st.markdown("""
<div class="hero">
<h1>Opening Momentum Scanner</h1>
<p>Scan the Nifty 500 EQ universe, review qualifying opening candles, and inspect stock charts.</p>
</div>
""", unsafe_allow_html=True)

st.markdown("### Current scanner configuration")
metrics = st.columns(4)
metrics[0].metric("Universe", "Nifty 500 EQ")
metrics[1].metric("Analysis timeframe", timeframe)
metrics[2].metric("Opening gain range", f"{minimum:.1f}%–{maximum:.1f}%")
market_open = now.weekday() < 5 and time(9, 15) <= now.time() <= time(15, 30)
metrics[3].metric("Market session", "Open" if market_open else "Outside hours")

st.markdown("### Scan a trading date")
date_col, button_col = st.columns([1, 2])
with date_col:
    selected_date = st.date_input("Trading date", value=today, max_value=today)
with button_col:
    st.write("")
    st.write("")
    fetch = st.button("⚡ Fetch Selected Date", type="primary", width="stretch")

if fetch:
    opening_end = (datetime.combine(selected_date, time(9, 15)) + timedelta(minutes=minutes)).time()
    if selected_date.weekday() >= 5:
        st.warning("The selected date is a weekend. Choose an NSE trading day.")
    elif selected_date == today and now.time() < opening_end:
        st.warning(f"Today's first {timeframe} candle is not complete yet. Try after {opening_end:%H:%M} IST.")
    else:
        progress = st.progress(0, text="Preparing Nifty 500 EQ scan")
        status = st.empty()

        def update(done, total):
            percent = min(int(done / total * 100), 100) if total else 0
            progress.progress(percent, text=f"Scanning Nifty 500 EQ: {done}/{total}")
            status.caption(f"{percent}% complete")

        try:
            with st.spinner(f"Fetching {timeframe} opening candles for {selected_date:%d %b %Y}..."):
                rows, scanned = scan_nifty500(selected_date, update)
            save_scan(
                rows, scanned, "date_fetch",
                message=f"Opening scan · {timeframe} · gain {minimum:.2f}%–{maximum:.2f}% · {gain_mode}",
                trade_date=selected_date,
            )
            st.success(f"Checked {scanned} EQ stocks and found {len(rows)} qualifying stocks.")
            st.rerun()
        except Exception as exc:
            save_scan([], 0, "date_fetch", status="error", message=str(exc), trade_date=selected_date)
            st.error(f"Scan failed: {exc}")

st.markdown(f"### Watchlist · {selected_date:%A, %d %B %Y}")
rows = get_watchlist(selected_date.isoformat())
watchlist = [dict(row) for row in rows]
if watchlist:
    frame = pd.DataFrame(watchlist)
    saved_timeframes = set(frame.get("analysis_timeframe", pd.Series(dtype=str)).astype(str))
    saved_ranges = {
        (round(float(row.get("min_gain_pct", 3.0)), 4), round(float(row.get("max_gain_pct", 9.0)), 4))
        for row in watchlist
    }
    if saved_timeframes and (saved_timeframes != {timeframe} or saved_ranges != {(round(minimum, 4), round(maximum, 4))}):
        st.warning("This saved watchlist uses different timeframe or gain settings. Fetch this date again to refresh it.")
    else:
        symbols = frame["symbol"].astype(str).tolist()
        gains = pd.to_numeric(frame["gain_pct"], errors="coerce")
        summary = st.columns(4)
        summary[0].metric("Qualified stocks", len(frame))
        summary[1].metric("Average gain", f"{gains.mean():.2f}%")
        best = frame.loc[gains.idxmax()] if gains.notna().any() else frame.iloc[0]
        summary[2].metric("Top gainer", f"{best['symbol']} · {float(best['gain_pct']):.2f}%")
        summary[3].metric("Combined volume", f"{int(pd.to_numeric(frame['volume'], errors='coerce').fillna(0).sum()):,}")

        selector = frame[["symbol", "company", "close", "gain_pct", "volume", "candle_time"]].copy()
        selector.columns = ["Symbol", "Company", "Close (₹)", "Opening gain %", "Volume", "Candle time"]
        search_col, sort_col = st.columns([2, 1])
        with search_col:
            search = st.text_input("Search stocks", placeholder="Symbol or company name").strip().lower()
        with sort_col:
            sort = st.selectbox("Sort by", ["Highest gain", "Highest volume", "Symbol A–Z"])
        if search:
            mask = selector["Symbol"].str.lower().str.contains(search, na=False) | selector["Company"].str.lower().str.contains(search, na=False)
            selector = selector.loc[mask]
        if sort == "Highest gain":
            selector = selector.sort_values("Opening gain %", ascending=False)
        elif sort == "Highest volume":
            selector = selector.sort_values("Volume", ascending=False)
        else:
            selector = selector.sort_values("Symbol")
        selector = selector.reset_index(drop=True)
        event = st.dataframe(
            selector, width="stretch", hide_index=True,
            height=min(420, 38 + 36 * max(1, len(selector))),
            on_select="rerun", selection_mode="single-row", key=f"watchlist_{selected_date.isoformat()}",
            column_config={
                "Close (₹)": st.column_config.NumberColumn("Close (₹)", format="₹%.2f"),
                "Opening gain %": st.column_config.NumberColumn("Opening gain %", format="%.2f%%"),
                "Volume": st.column_config.NumberColumn("Volume", format="%d"),
            },
        )
        selected_index = event.selection.rows[0] if event.selection.rows else 0
        if not selector.empty and selected_index < len(selector):
            symbol = str(selector.iloc[selected_index]["Symbol"])
            detail = frame.loc[frame["symbol"].astype(str) == symbol].iloc[0]
            st.markdown(f"#### {symbol} · {detail['company']}")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Open", f"₹{float(detail['open']):,.2f}")
            c2.metric("High", f"₹{float(detail['high']):,.2f}")
            c3.metric("Low", f"₹{float(detail['low']):,.2f}")
            c4.metric("Close", f"₹{float(detail['close']):,.2f}")
            @st.cache_data(ttl=300, show_spinner=False)
            def load_chart(stock, date_text, interval):
                return fetch_selected_stock_candles(stock, date.fromisoformat(date_text), interval)
            try:
                chart, source = load_chart(symbol, selected_date.isoformat(), timeframe)
                if chart is None or chart.empty:
                    st.info("No chart candles are available for this stock and date.")
                else:
                    st.caption(f"{source} · {len(chart)} candles · {timeframe}")
                    figure = build_stock_chart(chart, symbol, selected_date, float(detail["low"]), float(detail["high"]), timeframe)
                    st.plotly_chart(figure, width="stretch", config={"scrollZoom": True, "displaylogo": False, "responsive": True})
            except Exception as exc:
                st.error(f"Could not load the stock chart: {exc}")
        st.download_button(
            "⬇️ Download watchlist CSV",
            frame.to_csv(index=False).encode("utf-8"),
            f"nifty500_watchlist_{selected_date.isoformat()}.csv",
            "text/csv",
        )
else:
    st.info("No saved qualifying stocks for this date. Choose the date above and fetch its opening scan.")

st.markdown("### Recent scan activity")
history = get_scan_history(20)
if history:
    activity = pd.DataFrame([dict(row) for row in history])
    columns = [column for column in ("trade_date", "started_at", "source", "scanned_count", "selected_count", "status", "message") if column in activity.columns]
    activity = activity[columns]
    activity.columns = ["Trading date", "Scan time", "Trigger", "Scanned", "Selected", "Status", "Details"][:len(columns)]
    st.dataframe(activity, width="stretch", hide_index=True)
else:
    st.caption("No scan attempts recorded yet.")

st.caption("Research scanner only. It does not place orders or provide guaranteed trading signals.")
