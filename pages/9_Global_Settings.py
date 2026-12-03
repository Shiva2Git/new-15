import streamlit as st
from global_settings import get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Configure the existing NSE opening and intraday strategies.")
settings = get_global_settings()

with st.form("strategy_settings"):
    st.subheader("Strategy controls")
    strategy_1 = st.toggle("Strategy 1 · Opening Range", value=settings["strategy_1_enabled"])
    strategy_2 = st.toggle("Strategy 2 · Fibonacci Sweep / Reclaim", value=settings["strategy_2_enabled"])
    strategy_3 = st.toggle("Strategy 3 · Price-Action Bullish Reversal", value=settings["strategy_3_enabled"])
    strategy_5 = st.toggle("Strategy 5 · Opening Candle Breakout", value=settings["strategy_5_enabled"])
    st.divider()
    st.subheader("Opening-stock eligibility")
    min_gain = st.number_input("Minimum gain (%)", min_value=0.0, max_value=100.0, value=float(settings["min_gain_pct"]), step=0.5)
    max_gain = st.number_input("Maximum gain (%)", min_value=0.0, max_value=100.0, value=float(settings["max_gain_pct"]), step=0.5)
    min_volume = st.number_input("Minimum opening 15-minute volume", min_value=0, value=int(settings["min_opening_15m_volume"]), step=1000)
    submitted = st.form_submit_button("💾 Save Settings", type="primary", width="stretch")

if submitted:
    try:
        save_global_settings(
            strategy_1_enabled=strategy_1, strategy_2_enabled=strategy_2,
            strategy_3_enabled=strategy_3, strategy_5_enabled=strategy_5,
            min_gain_pct=min_gain, max_gain_pct=max_gain,
            min_opening_15m_volume=min_volume,
        )
        st.success("Strategy settings saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Current configuration")
for label, key in (
    ("Opening Range", "strategy_1_enabled"),
    ("Fibonacci Sweep / Reclaim", "strategy_2_enabled"),
    ("Price-Action Bullish Reversal", "strategy_3_enabled"),
    ("Opening Candle Breakout", "strategy_5_enabled"),
):
    st.write(f"{label}: {'ON' if settings[key] else 'OFF'}")
st.caption("Changes apply to the existing strategy monitors. Pattern scanners are not configured on this version.")
