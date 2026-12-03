import streamlit as st
from global_settings import get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("The scanner first filters Nifty 500 EQ stocks using the first (large bullish impulse) candle gain, then checks the latest three completed 15-minute candles for your chart pattern.")
settings = get_global_settings()

with st.form("pattern_timeframe_settings"):
    st.subheader("First-level stock selection · 15-minute candle gain")
    gain_cols = st.columns(2)
    min_gain = gain_cols[0].number_input(
        "Minimum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["min_gain_pct"]), step=0.5, format="%.2f",
        help="Calculated from the first, large bullish candle in the three-candle setup, using its open and close."
    )
    max_gain = gain_cols[1].number_input(
        "Maximum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["max_gain_pct"]), step=0.5, format="%.2f",
        help="Only stocks whose first, bullish impulse candle is inside this open-to-close gain range proceed to pattern matching."
    )
    st.caption("Gain % = (first pattern candle close − first pattern candle open) ÷ first pattern candle open × 100. Incomplete candles are ignored.")
    st.divider()
    st.subheader("Buy-alert candle pattern · 15 minutes only")
    st.markdown(
        "1. **First candle:** a strong bullish candle with a large body.\\n"
        "2. **Second candle:** a smaller bullish candle near the top of the first candle.\\n"
        "3. **Third candle:** a compact candle near the top; it may be bullish, bearish or doji, and its wick is allowed.\\n\\n"
        "Both pause candles must hold in the upper half of the first candle. The buy alert is sent only after candle 3 closes. "
        "No 5-minute breakout or 1-hour confirmation is used."
    )
    st.info("The previous four chart patterns are no longer used by this scanner. The existing 15-minute open-to-close gain filter remains active.")
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")

if submitted:
    if min_gain > max_gain:
        st.error("Minimum gain cannot be greater than maximum gain.")
    else:
        try:
            save_global_settings(("15m",), min_gain, max_gain)
            st.success("15-minute gain range saved.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Active configuration")
cols = st.columns(3)
cols[0].metric("Minimum 15m gain", f'{settings["min_gain_pct"]:.2f}%')
cols[1].metric("Maximum 15m gain", f'{settings["max_gain_pct"]:.2f}%')
cols[2].metric("Pattern timeframe", "15 Minutes")
st.caption("Only completed 15-minute candles are used. A matching third candle triggers the buy alert at its close.")
