import streamlit as st

from global_settings import TIMEFRAME_OPTIONS, STRATEGY_KEYS, get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("Configure the core Nifty 500 opening-candle scanner. All strategies start disabled.")

current = get_global_settings()
labels = {
    "strategy_1_enabled": ("Strategy 1 · Opening Range", "Opening-range breakout setup."),
    "strategy_2_enabled": ("Strategy 2 · Fibonacci Reversal", "Fibonacci sweep and reclaim setup."),
    "strategy_3_enabled": ("Strategy 3 · Price Action Reversal", "Bullish support rejection and structure-shift setup."),
    "strategy_4_enabled": ("Strategy 4 · Box Range", "Consolidation breakout and retest setup."),
    "strategy_5_enabled": ("Strategy 5 · Opening Candle Breakout", "Opening-candle breakout confirmation setup."),
}

with st.form("global_scanner_settings"):
    st.subheader("Analysis timeframe")
    timeframe = st.radio(
        "Default scanner timeframe",
        options=list(TIMEFRAME_OPTIONS),
        index=list(TIMEFRAME_OPTIONS).index(current["timeframe"]),
        horizontal=True,
        format_func=lambda value: {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[value],
    )
    st.subheader("Opening candle gain filter")
    c1, c2 = st.columns(2)
    with c1:
        minimum = st.number_input("Minimum gain (%)", min_value=0.0, max_value=100.0, value=float(current["min_gain_pct"]), step=0.5)
    with c2:
        maximum = st.number_input("Maximum gain (%)", min_value=0.0, max_value=100.0, value=float(current["max_gain_pct"]), step=0.5)
    gain_mode = st.selectbox(
        "Gain calculation method",
        options=["Open-to-Close", "Low-to-High"],
        index=0 if current["gain_mode"] == "open_close" else 1,
    )
    st.subheader("Opening candle filters")
    min_volume = st.number_input(
        "Minimum 15-minute opening candle volume",
        min_value=0, max_value=1_000_000_000,
        value=int(current["min_opening_15m_volume"]), step=1000,
    )
    pattern_enabled = st.toggle(
        "Require bullish 15-minute candle pattern",
        value=bool(current["bullish_15m_pattern_enabled"]),
        help="Requires a bullish candle body with controlled upper and lower wicks.",
    )
    st.divider()
    st.subheader("Strategy controls")
    st.caption("Every strategy is OFF by default. Enable only the strategies you want to run.")
    left, right = st.columns(2)
    strategy_flags = {}
    for index, key in enumerate(STRATEGY_KEYS):
        column = left if index % 2 == 0 else right
        label, help_text = labels[key]
        with column:
            strategy_flags[key] = st.toggle(label, value=bool(current[key]), help=help_text)
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")

if submitted:
    try:
        save_global_settings(
            timeframe, minimum, maximum,
            "open_close" if gain_mode == "Open-to-Close" else "low_high",
            strategy_flags,
            min_opening_15m_volume=min_volume,
            bullish_15m_pattern_enabled=pattern_enabled,
        )
        st.success("Global settings saved.")
        st.rerun()
    except Exception as exc:
        st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Current configuration")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Timeframe", {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[current["timeframe"]])
c2.metric("Minimum gain", f"{current['min_gain_pct']:.1f}%")
c3.metric("Maximum gain", f"{current['max_gain_pct']:.1f}%")
c4.metric("Minimum 15m volume", f"{current['min_opening_15m_volume']:,}")
for key in STRATEGY_KEYS:
    st.write(f"{labels[key][0]}: **{'ON' if current[key] else 'OFF'}**")
