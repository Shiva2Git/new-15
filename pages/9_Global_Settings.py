import streamlit as st
from global_settings import TIMEFRAME_OPTIONS, get_selected_timeframes, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Choose enabled timeframes. Live schedule: 5m from 09:15–10:00, then 15m and 1h from 10:01–15:31 IST.")
current_timeframes = get_selected_timeframes()
labels = {"5m":"5 Minutes","15m":"15 Minutes","1h":"1 Hour"}
with st.form("pattern_timeframe_settings"):
    st.subheader("Active scanner timeframes")
    selected = st.multiselect("Select one or more timeframes", options=list(TIMEFRAME_OPTIONS),
        default=list(current_timeframes), format_func=lambda value: labels[value],
        help="Your selection enables timeframes; the session schedule decides when each enabled timeframe runs. Higher-timeframe setups need a later completed 5m close above both reference highs.")
    st.info("Four chart-image-based patterns are scanned independently. 09:15–10:00: enabled 5m patterns. 10:01–15:31: enabled 15m / 1h patterns. Every 15m / 1h setup requires a completed 5m candle close strictly above BOTH reference highs; wick-only breaks are ignored.")
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")
if submitted:
    if not selected:
        st.error("Select at least one timeframe.")
    else:
        try:
            save_global_settings(selected)
            st.success("Timeframe selection saved. The session schedule will apply automatically.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")
st.divider()
st.subheader("Active configuration")
cols = st.columns(3)
for col, tf in zip(cols, TIMEFRAME_OPTIONS):
    col.metric(labels[tf], "ON" if tf in current_timeframes else "OFF")
st.caption("Selections are stored in SQL. Historical Fetch applies the same candle-time windows.")
