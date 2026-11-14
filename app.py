import logging
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import get_available_dates, get_scan_history, get_watchlist, init_db, save_scan
from scanner import MAX_PRICE, MIN_GAIN_PCT, MIN_PRICE, scan_nifty500
from scheduler import start_scheduler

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
today = now.date().isoformat()

with st.sidebar:
    st.markdown("## 📈 NSE Momentum")
    st.caption("Nifty 500 · Opening 15-minute scanner")
    st.divider()
    st.markdown("**Strategy rules**")
    st.write("• Candle: 9:15–9:30 AM")
    st.write("• Minimum gain: 3.5%")
    st.write("• Price: ₹50–₹3,000")
    st.write("• Scan: 9:31 AM IST")
    st.divider()
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")
    st.caption("Scheduler running" if scheduler.running else "Scheduler stopped")
    st.caption("Data: Yahoo Finance")

st.markdown("""
<div class="hero">
<h1>Opening Momentum Scanner</h1>
<p>Find Nifty 500 stocks with a strong first 15-minute move and preserve the day's watchlist.</p>
</div>
""", unsafe_allow_html=True)

rows_today = get_watchlist(today)
c1,c2,c3,c4 = st.columns(4)
c1.metric("Today's selected",len(rows_today))
c2.metric("Minimum gain",f"{MIN_GAIN_PCT:.1f}%")
c3.metric("Price range",f"₹{MIN_PRICE:,.0f}–₹{MAX_PRICE:,.0f}")
market_open = now.weekday()<5 and time(9,15)<=now.time()<=time(15,30)
c4.metric("Market session","Open" if market_open else "Outside hours")

a,b=st.columns([1,2])
with a:
    fetch=st.button("⚡ Fetch Stocks Now",type="primary",use_container_width=True)
with b:
    st.info("Automatic weekday scan at 9:31 AM IST. Manual fetch applies exactly the same filters.")

if fetch:
    if now.weekday()>=5:
        st.warning("NSE is normally closed on weekends.")
    elif now.time()<time(9,31):
        st.warning("Fetch after 9:31 AM IST, once the first 15-minute candle is complete.")
    else:
        progress=st.progress(0,text="Preparing Nifty 500 scan")
        def update(done,total):
            progress.progress(min(int(done/total*100),100),text=f"Scanning Nifty 500: {done}/{total}")
        try:
            with st.spinner("Downloading 15-minute candles and applying filters..."):
                selected,scanned=scan_nifty500(update)
            save_scan(selected,scanned,"manual",message="Manual fetch completed.")
            st.success(f"Checked {scanned} stocks; found {len(selected)} qualifying stocks.")
            st.rerun()
        except Exception as exc:
            save_scan([],0,"manual",status="error",message=str(exc))
            st.error(f"Fetch failed: {exc}")

st.markdown("### Today's momentum watchlist")
if rows_today:
    frame=pd.DataFrame([dict(x) for x in rows_today])
    view=frame[["symbol","company","close","gain_pct","open","high","low","volume","candle_time","source"]].copy()
    view.columns=["Symbol","Company","Price (₹)","Gain %","Open","High","Low","Volume","15m candle time","Added by"]
    st.dataframe(view,use_container_width=True,hide_index=True,column_config={
        "Gain %":st.column_config.NumberColumn(format="%.2f%%"),
        "Price (₹)":st.column_config.NumberColumn(format="₹%.2f"),
        "Volume":st.column_config.NumberColumn(format="%d")
    })
    st.download_button("⬇️ Download today's watchlist CSV",frame.to_csv(index=False).encode("utf-8"),f"nifty500_watchlist_{today}.csv","text/csv")
else:
    st.info("No qualifying stocks stored for today yet. The list appears after the scheduled scan or a successful manual fetch.")

st.markdown("### Scan activity")
runs=get_scan_history(15)
if runs:
    activity=pd.DataFrame([dict(x) for x in runs])[["started_at","source","scanned_count","selected_count","status","message"]]
    activity.columns=["Time","Trigger","Scanned","Selected","Status","Details"]
    st.dataframe(activity,use_container_width=True,hide_index=True)
else:
    st.caption("No scan attempts recorded yet.")

with st.expander("Browse previous watchlists"):
    dates=get_available_dates()
    if dates:
        chosen=st.selectbox("Trading date",dates)
        previous=get_watchlist(chosen)
        if previous:
            st.dataframe(pd.DataFrame([dict(x) for x in previous]),use_container_width=True,hide_index=True)
    else:
        st.caption("Historical watchlists will appear after the first scan.")

st.caption("Research watchlist only. A qualifying candle is a momentum filter, not a buy recommendation.")
