import streamlit as st

from global_settings import get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Configure the opening-stock eligibility filters.")
settings = get_global_settings()

with st.form("opening_stock_settings"):
    st.subheader("Opening-stock eligibility")
    min_gain = st.number_input(
        "Minimum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["min_gain_pct"]), step=0.5,
    )
    max_gain = st.number_input(
        "Maximum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["max_gain_pct"]), step=0.5,
    )
    min_volume = st.number_input(
        "Minimum opening 15-minute volume", min_value=0,
        value=int(settings["min_opening_15m_volume"]), step=1000,
    )
    submitted = st.form_submit_button("💾 Save Settings", type="primary", width="stretch")

if submitted:
    try:
        save_global_settings(
            min_gain_pct=min_gain,
            max_gain_pct=max_gain,
            min_opening_15m_volume=min_volume,
        )
        st.success("Opening-stock settings saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Current configuration")
st.write(f"Minimum gain: **{settings['min_gain_pct']:.1f}%**")
st.write(f"Maximum gain: **{settings['max_gain_pct']:.1f}%**")
st.write(f"Minimum opening volume: **{settings['min_opening_15m_volume']:,}**")
