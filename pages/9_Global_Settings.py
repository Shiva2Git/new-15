import streamlit as st

from global_settings import TIMEFRAME_OPTIONS, get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("These settings control the Opening Momentum scanner, independent AI eligibility checks and Historical Market Replay. Strategies 1–4 retain their own strategy-specific candle rules.")

current = get_global_settings()
with st.form("global_analysis_settings"):
    st.subheader("Default analysis timeframe")
    timeframe = st.radio(
        "Select one timeframe",
        options=list(TIMEFRAME_OPTIONS),
        index=list(TIMEFRAME_OPTIONS).index(current["timeframe"]),
        horizontal=True,
        format_func=lambda value: {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[value],
    )
    st.subheader("Opening candle gain filter")
    gain_col1, gain_col2 = st.columns(2)
    with gain_col1:
        minimum = st.number_input("Minimum gain (%)", min_value=0.0, max_value=100.0, value=float(current["min_gain_pct"]), step=0.5)
    with gain_col2:
        maximum = st.number_input("Maximum gain (%)", min_value=0.0, max_value=100.0, value=float(current["max_gain_pct"]), step=0.5)
    gain_mode_label = st.selectbox(
        "Gain calculation method",
        options=["Open-to-Close", "Low-to-High"],
        index=0 if current["gain_mode"] == "open_close" else 1,
    )
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", use_container_width=True)

if submitted:
    if minimum > maximum:
        st.error("Minimum gain cannot exceed maximum gain.")
    else:
        try:
            saved = save_global_settings(timeframe, minimum, maximum, "open_close" if gain_mode_label == "Open-to-Close" else "low_high")
            st.success("Global settings saved. New scans, AI eligibility checks and replay sessions will use these values.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Active application settings")
a, b, c = st.columns(3)
a.metric("Analysis timeframe", {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[current["timeframe"]])
b.metric("Minimum gain", f"{current['min_gain_pct']:.1f}%")
c.metric("Maximum gain", f"{current['max_gain_pct']:.1f}%")
st.caption("The opening candle starts at 09:15 IST. Its end time is determined by the selected timeframe. Example: 5m = 09:15–09:20, 15m = 09:15–09:30, 1h = 09:15–10:15.")
