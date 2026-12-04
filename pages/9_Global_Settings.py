import streamlit as st

from global_settings import get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("The detector uses 15-minute candles only. Tune candle proportions below.")

settings = get_global_settings()
with st.form("pattern_settings"):
    st.subheader("Candle 1 · bullish impulse")
    impulse_body = st.slider("Minimum body / full candle range", 0.30, 0.95, settings["impulse_min_body_to_range"], 0.01)
    impulse_wick = st.slider("Maximum size of each wick / full range", 0.01, 0.45, settings["impulse_max_each_wick_to_range"], 0.01)
    st.subheader("Candles 2 and 3 · small pause candles")
    pause_body = st.slider("Maximum body / full candle range", 0.05, 0.70, settings["pause_max_body_to_range"], 0.01)
    pause_wick = st.slider("Maximum size of each wick / full range", 0.01, 0.50, settings["pause_max_each_wick_to_range"], 0.01)
    submitted = st.form_submit_button("💾 Save pattern settings", type="primary", use_container_width=True)

if submitted:
    try:
        save_global_settings(
            impulse_min_body_to_range=impulse_body,
            impulse_max_each_wick_to_range=impulse_wick,
            pause_max_body_to_range=pause_body,
            pause_max_each_wick_to_range=pause_wick,
        )
        st.success("Pattern settings saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Fixed stock filters")
st.write("**Timeframe:** 15 minutes only")
st.write("**Stock price:** ₹150–₹3,000")
st.write("**Third candle volume:** greater than 20,000")
st.write("**Universe:** nifty.csv, EQ series only")
st.caption("A match requires all three candles to pass. Candle 2 and candle 3 can each be bullish or bearish.");
