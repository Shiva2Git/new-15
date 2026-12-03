import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from database import init_db
from scheduler import start_scheduler
from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="NSE Trading Dashboard", page_icon="📈", layout="wide")

init_db()
scheduler = start_scheduler()
now = datetime.now(IST)
settings = get_global_settings()

st.title("📈 NSE Trading Dashboard")
st.caption("Nifty 500 EQ · Opening-momentum stock scanner · India market time")

left, right = st.columns(2)
with left:
    st.subheader("Opening-stock eligibility")
    st.write(f"Minimum gain: **{settings['min_gain_pct']:.1f}%**")
    st.write(f"Maximum gain: **{settings['max_gain_pct']:.1f}%**")
    st.write(f"Minimum opening 15-minute volume: **{settings['min_opening_15m_volume']:,}**")
with right:
    st.subheader("Runtime")
    st.write(f"India time: **{now:%d %b %Y, %I:%M:%S %p}**")
    st.write("Background scheduler: **Running**" if scheduler.running else "Background scheduler: **Stopped**")

st.info("Opening gap-up 5-minute pattern scanner: checks the first three completed candles (9:15–9:30 IST) and sends Telegram alerts for matching Nifty 500 EQ stocks. Scheduled retries run at 9:32, 9:35 and 9:38 AM.")
