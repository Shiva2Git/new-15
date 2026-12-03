import streamlit as st
from global_settings import get_global_settings, save_global_settings, TIMEFRAME_OPTIONS

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("The scanner checks every stock in the Nifty 500 EQ universe for your three-candle pattern. There is no minimum/maximum gain shortlist.")
settings = get_global_settings()
# Backward-compatible defaults protect the page during Streamlit Cloud module
# cache/restart transitions when an older global_settings module is still loaded.
bullish_pattern_enabled = settings.get(
    "bullish_manipulation_pattern_enabled",
    settings.get("bullish_15m_pattern_enabled", True),
)
market_fall_pattern_enabled_saved = settings.get("market_fall_manipulation_pattern_enabled", True)
current = settings.get("selected_timeframes", ("15m",))[0]

with st.form("pattern_timeframe_settings"):
    st.subheader("Pattern scan timeframe")
    pattern_enabled = st.toggle(
        "Bullish impulse → manipulation pattern scanner",
        value=bullish_pattern_enabled,
        help="OFF completely skips this pattern scan and its Telegram alerts. Other scanners are not affected.",
    )
    market_fall_pattern_enabled = st.toggle(
        "Market Fall → Manipulation → Breakout scanner",
        value=market_fall_pattern_enabled_saved,
        help="OFF disables this separate bearish-fall/manipulation/bullish-breakout pattern. It does not affect the bullish impulse pattern.",
    )
    selected = st.selectbox(
        "Choose candle timeframe",
        options=list(TIMEFRAME_OPTIONS),
        index=list(TIMEFRAME_OPTIONS).index(current),
        format_func=lambda value: {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[value],
        help="The same three-candle pattern is searched on every Nifty 500 EQ stock using this timeframe."
    )
    st.divider()
    st.subheader("Buy-alert pattern")
    st.markdown(
        "1. **First candle:** a strong bullish candle with a large body.\n"
        "2. **Second candle:** a smaller bullish candle near the top of the first candle.\n"
        "3. **Third candle:** a compact candle near the top; it may be bullish, bearish or doji, and its wick is allowed.\n\n"
        "Both pause candles must hold in the upper half of the first candle. A buy alert is sent after the third selected-timeframe candle closes."
    )
    st.info("Every stock is checked directly. No gain filter, no shortlist, and no 5-minute breakout confirmation unless 5m is the selected pattern timeframe.")
    submitted = st.form_submit_button("💾 Save Settings", type="primary", width="stretch")

if submitted:
    try:
        save_global_settings(
            selected,
            pattern_enabled=pattern_enabled,
            market_fall_pattern_enabled=market_fall_pattern_enabled,
        )
        st.success("Pattern timeframe and both independent scanner switches saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Active configuration")
st.metric("Selected pattern timeframe", {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[current])
st.metric("Bullish impulse/manipulation scanner", "ON" if bullish_pattern_enabled else "OFF")
st.metric("Market Fall/manipulation/breakout scanner", "ON" if market_fall_pattern_enabled_saved else "OFF")
st.caption("Each switch is independent. Turning OFF a pattern prevents that pattern from scanning or alerting once its scanner is connected; other scanners remain unchanged.")
