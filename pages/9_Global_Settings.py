import streamlit as st
from global_settings import get_global_settings, save_global_settings, TIMEFRAME_OPTIONS

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Choose which independent candle-pattern scanners run across the Nifty 500 EQ universe.")
settings = get_global_settings()
bullish_saved = settings.get("bullish_manipulation_pattern_enabled", True)
market_saved = settings.get("market_fall_manipulation_pattern_enabled", True)
both_saved = settings.get("both_patterns_enabled", False)
current = settings.get("selected_timeframes", ("15m",))[0]

with st.form("pattern_timeframe_settings"):
    st.subheader("Pattern scanner controls")
    both_enabled = st.toggle("Both Patterns", value=both_saved,
        help="When ON, both scanners run regardless of the two individual switches below.")
    bullish_enabled = st.toggle("Bullish Impulse → Manipulation", value=bullish_saved)
    market_fall_enabled = st.toggle("Market Fall → Manipulation → Bullish Breakout", value=market_saved)
    selected = st.selectbox("Choose candle timeframe", options=list(TIMEFRAME_OPTIONS),
        index=list(TIMEFRAME_OPTIONS).index(current),
        format_func=lambda value: {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[value])
    st.divider()
    st.subheader("Pattern rules")
    st.markdown(
        "**Bullish Impulse:** a strong bullish candle followed by two or more compact manipulation candles.\n\n"
        "**Market Fall Breakout:** a meaningful decline, at least two compact pause candles near the lows, "
        "then a completed candle closing strictly above the fixed manipulation high. A wick-only break is not a signal. "
        "A completed close below the manipulation low invalidates the setup."
    )
    st.info("Both Patterns ON overrides the two individual switches. If Both Patterns is OFF, each scanner follows its own switch.")
    submitted = st.form_submit_button("💾 Save Settings", type="primary", width="stretch")

if submitted:
    try:
        save_global_settings(selected, pattern_enabled=bullish_enabled,
            market_fall_pattern_enabled=market_fall_enabled, both_patterns_enabled=both_enabled)
        st.success("Scanner switches and timeframe saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

effective_bullish = both_saved or bullish_saved
effective_market = both_saved or market_saved
st.divider()
st.subheader("Active configuration")
st.write("Both Patterns override: " + ("ON" if both_saved else "OFF"))
st.write("Bullish Impulse scanner: " + ("ON" if effective_bullish else "OFF"))
st.write("Market Fall Breakout scanner: " + ("ON" if effective_market else "OFF"))
st.metric("Selected timeframe", {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[current])
