import streamlit as st

from global_settings import get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Choose one timeframe. The existing three-candle pattern and the added bullish breakout combinations use only this selected timeframe.")

settings = get_global_settings()
timeframe_labels = {
    "5m": "5 minutes",
    "15m": "15 minutes",
    "1h": "1 hour",
    "1d": "1 day",
}
with st.form("pattern_settings"):
    st.subheader("Scanner timeframe")
    selected_timeframe = st.selectbox(
        "Select timeframe",
        options=["5m", "15m", "1h", "1d"],
        index=["5m", "15m", "1h", "1d"].index(settings["timeframe"]),
        format_func=lambda value: timeframe_labels[value],
        help="The dashboard will scan only the selected timeframe. Changing this setting does not combine signals from other timeframes.",
    )
    scheduler_enabled = st.checkbox(
        "Enable automatic pattern scanner",
        value=settings["scheduler_enabled"],
        help="Scan the stock universe after each completed candle using the selected timeframe, then send Telegram alerts for new pattern matches.",
    )
    submitted = st.form_submit_button("💾 Save global settings", type="primary", use_container_width=True)

if submitted:
    try:
        save_global_settings(
            timeframe=selected_timeframe,
            scheduler_enabled=scheduler_enabled,
        )
        for key in ("pattern_scan_result", "pattern_scan_date", "pattern_scan_timeframe"):
            st.session_state.pop(key, None)
        st.success(f"Settings saved. Scanner timeframe: {timeframe_labels[selected_timeframe]}. Old scan results cleared; run a fresh scan.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Fixed stock filters")
st.write("**Stock price:** ₹150–₹3,000")
st.write("**Existing pattern:** third candle volume greater than 20,000")
st.write("**Breakout BUY setup:** breakout candle volume greater than 20,000")
st.write("**Universe:** nifty.csv, EQ series only")
st.write("**Existing pattern:** Candle 1 must be bullish. Candles 2 and 3 may be bullish or bearish, and each must have a smaller real body than Candle 1. Wick size and body-to-range percentages are not used to select candles.")
st.write("**Additional breakout combinations:** 1, 2, or 3 consecutive bullish impulse candles, followed by 1–5 smaller-body consolidation candles. A completed candle must close above the first bullish candle close to trigger a BUY alert.")
st.write("**Duplicate BUY protection:** one breakout BUY alert per stock per trading day across all timeframes. After a BUY alert is sent, that stock is excluded from further scans until the next trading day.")
st.caption("Only completed candles are evaluated. The automatic scheduler follows the timeframe selected above and sends Telegram alerts for new matches and confirmed breakouts.")
st.caption("The in-app scheduler runs while the Streamlit app process is awake. A sleeping or restarted hosting process cannot run background scans until the app wakes again.")
