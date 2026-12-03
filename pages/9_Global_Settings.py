import streamlit as st
from global_settings import TIMEFRAME_OPTIONS, get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Choose which candle timeframes the Nifty 500 bullish-pattern scanner and live scheduler monitor.")
current = get_global_settings()
labels = {"5m":"5 Minutes","15m":"15 Minutes","1h":"1 Hour"}
with st.form("pattern_timeframe_settings"):
    st.subheader("Active scanner timeframes")
    selected = st.multiselect("Select one or more timeframes", options=list(TIMEFRAME_OPTIONS),
        default=list(current["selected_timeframes"]), format_func=lambda value: labels[value],
        help="Selected timeframes run independently. 5m uses the bullish impulse/pullback pattern. 15m and 1h use their completed candle close as a level confirmed by a later completed 5m candle.")
    st.info("5m only: existing bullish impulse + 1–3 candle pullback + bullish breakout pattern. 15m / 1h: wait for the higher-timeframe candle to close, then alert only when a later 5m candle breaks and closes above its close.")
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")
if submitted:
    if not selected:
        st.error("Select at least one timeframe.")
    else:
        try:
            save_global_settings(selected)
            st.success("Selected timeframes saved. The live scheduler will use this selection.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")
st.divider()
st.subheader("Active configuration")
cols = st.columns(3)
for col, tf in zip(cols, TIMEFRAME_OPTIONS):
    col.metric(labels[tf], "ON" if tf in current["selected_timeframes"] else "OFF")
st.caption("Selections are stored in SQL and read by the scheduler on every scan cycle.")
