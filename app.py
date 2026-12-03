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
st.caption("Nifty 500 EQ · Existing strategy monitors · India market time")
st.subheader("Strategy status")
strategies = [
    ("Strategy 1", "Opening Range", "strategy_1_enabled"),
    ("Strategy 2", "Fibonacci Sweep / Reclaim", "strategy_2_enabled"),
    ("Strategy 3", "Price-Action Bullish Reversal", "strategy_3_enabled"),
    ("Strategy 5", "Opening Candle Breakout", "strategy_5_enabled"),
]
cols = st.columns(4)
for col, (number, name, key) in zip(cols, strategies):
    col.metric(number, "ON" if settings[key] else "OFF", name)
st.divider()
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
st.info("Pattern scanners, their dashboard, and their scheduled alerts have been removed from v3. The other strategy monitors remain available.")
