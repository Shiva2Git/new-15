import streamlit as st
from global_settings import TIMEFRAME_OPTIONS, get_global_settings, get_selected_timeframes, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("The stock filter starts after 09:31 IST using the latest completed 15-minute candle. Chart patterns are checked only for stocks passing the gain filter.")
settings = get_global_settings()
current_timeframes = get_selected_timeframes()
labels = {"5m":"5 Minutes","15m":"15 Minutes","1h":"1 Hour"}

with st.form("pattern_timeframe_settings"):
    st.subheader("First-level stock selection · 15-minute candle gain")
    gain_cols = st.columns(2)
    min_gain = gain_cols[0].number_input(
        "Minimum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["min_gain_pct"]), step=0.5, format="%.2f",
        help="Calculated from the completed 15-minute candle open to close."
    )
    max_gain = gain_cols[1].number_input(
        "Maximum gain (%)", min_value=0.0, max_value=100.0,
        value=float(settings["max_gain_pct"]), step=0.5, format="%.2f",
        help="Only stocks with open-to-close gain inside this range proceed to chart-pattern analysis."
    )
    st.caption("Gain % = (15m candle close − 15m candle open) ÷ 15m candle open × 100. Incomplete candles are ignored.")

    st.divider()
    st.subheader("Chart-pattern timeframes")
    selected = st.multiselect(
        "Select chart-pattern timeframes", options=list(TIMEFRAME_OPTIONS),
        default=list(current_timeframes), format_func=lambda value: labels[value],
        help="15m and 1h are pattern timeframes. Completed 5m candles are used automatically to confirm higher-timeframe breakouts."
    )
    st.info("Live flow: after 09:31, scan the Nifty 500 EQ universe for the latest completed 15m candle in your gain range. Run the four existing chart patterns only on shortlisted stocks. A 15m / 1h setup still needs a completed 5m close strictly above both reference candle closes; wick-only breaks are ignored.")
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")

if submitted:
    if not selected:
        st.error("Select at least one chart-pattern timeframe.")
    elif min_gain > max_gain:
        st.error("Minimum gain cannot be greater than maximum gain.")
    else:
        try:
            save_global_settings(selected, min_gain, max_gain)
            st.success("Gain range and timeframe settings saved.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Active configuration")
cols = st.columns(5)
cols[0].metric("Minimum 15m gain", f'{settings["min_gain_pct"]:.2f}%')
cols[1].metric("Maximum 15m gain", f'{settings["max_gain_pct"]:.2f}%')
for col, tf in zip(cols[2:], ("15m", "1h", "5m")):
    col.metric(labels[tf], "ON" if tf in current_timeframes else "OFF")
st.caption("The 5m timeframe is confirmation data for 15m / 1h patterns; the gain filter itself always uses completed 15m candles.")
