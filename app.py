import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import init_db
from scheduler import start_scheduler
from bullish_pattern_scanner import scan_bullish_patterns, MIN_PRICE, MAX_PRICE, MIN_VOLUME

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="Nifty 500 Bullish Pattern Scanner", page_icon="📈", layout="wide")
init_db()
scheduler = start_scheduler()
now = datetime.now(IST)

st.markdown("""
<style>
.stApp{background:#0b1120}
[data-testid="stSidebar"]{background:#111a2e}
.hero{padding:22px 26px;border:1px solid #263653;border-radius:16px;background:linear-gradient(120deg,#14243d,#101827);margin-bottom:16px}
.hero h1{margin:0;color:#f4f7fb;font-size:28px}
.hero p{color:#9fb0c8;margin:8px 0 0}
</style>
<div class="hero">
<h1>📈 Nifty 500 Bullish Pattern Scanner</h1>
<p>Confirmed bullish pullback breakouts on 5m, 15m and 1h candles.</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### Scan rules")
    st.write("• Universe: Nifty 500 · EQ")
    st.write("• Timeframes: 5m · 15m · 1h")
    st.write(f"• Price: ₹{MIN_PRICE:,.0f}–₹{MAX_PRICE:,.0f}")
    st.write(f"• Signal candle volume: > {MIN_VOLUME:,}")
    st.write("• Confirmation: bullish candle closes above 1–3 small pullback candles")
    st.divider()
    st.caption("Data: Yahoo Finance intraday OHLCV")
    st.caption("Scheduler: running" if scheduler.running else "Scheduler: stopped")
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")

st.markdown("### Select trading date")
selected_date = st.date_input("Trading date", value=now.date(), max_value=now.date())
if st.button("⚡ Fetch Bullish Pattern Stocks", type="primary", width="stretch"):
    if selected_date.weekday() >= 5:
        st.warning("Choose an NSE trading day.")
    else:
        bar = st.progress(0, text="Preparing Nifty 500 EQ scan…")
        status = st.empty()
        def update(done, total):
            pct = int(done / total * 100) if total else 0
            bar.progress(pct, text=f"Scanning stock/timeframe combinations: {done}/{total}")
            status.caption(f"{pct}% complete")
        try:
            with st.spinner(f"Scanning 5m, 15m and 1h candles for {selected_date:%d %b %Y}…"):
                result = scan_bullish_patterns(selected_date, update, send_alerts=False)
            st.session_state["pattern_scan_date"] = selected_date.isoformat()
            st.session_state["pattern_scan_results"] = result["results"]
            st.session_state["pattern_scan_count"] = result["scanned"]
            st.success(f"Checked {result['scanned']:,} stock/timeframe combinations; found {len(result['results'])} signals.")
        except Exception as exc:
            logging.exception("Manual pattern scan failed")
            st.error(f"Scan failed: {exc}")

result_date = st.session_state.get("pattern_scan_date")
results = st.session_state.get("pattern_scan_results", [])
if result_date:
    st.markdown(f"### Results · {date.fromisoformat(result_date):%A, %d %B %Y}")
    st.caption(f"{st.session_state.get('pattern_scan_count', 0):,} stock/timeframe combinations checked.")
    if results:
        frame = pd.DataFrame(results)
        metrics = st.columns(4)
        metrics[0].metric("Signals", len(frame))
        metrics[1].metric("Unique stocks", frame["symbol"].nunique())
        metrics[2].metric("5m signals", int((frame["timeframe"] == "5m").sum()))
        metrics[3].metric("15m + 1h signals", int(frame["timeframe"].isin(["15m", "1h"]).sum()))
        view = frame[["symbol", "company", "timeframe", "pattern", "price", "breakout_level", "volume", "signal_time"]].copy()
        view.columns = ["Symbol", "Company", "Timeframe", "Pattern", "Price (₹)", "Breakout (₹)", "Volume", "Signal time"]
        st.dataframe(view, width="stretch", hide_index=True, column_config={
            "Price (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Breakout (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Volume": st.column_config.NumberColumn(format="%d"),
        })
        st.download_button("⬇️ Download results", frame.to_csv(index=False).encode("utf-8"),
                           f"bullish_patterns_{result_date}.csv", "text/csv")
    else:
        st.info("No confirmed bullish pullback breakout matched the filters on this date.")
else:
    st.info("Press Fetch to scan the Nifty 500 EQ universe across all three timeframes. The old 15-minute opening gain filter is removed.")

st.caption("Yahoo Finance intraday history is limited: 5m/15m data has a shorter retention window than 1h data.")
