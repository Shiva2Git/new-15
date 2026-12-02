import streamlit as st

from global_settings import TIMEFRAME_OPTIONS, AGENT_TIMEFRAME_OPTIONS, get_global_settings, save_global_settings

st.set_page_config(page_title="Global Settings", page_icon="⚙️", layout="wide")
st.title("⚙️ Global Settings")
st.caption("These settings control the Opening Momentum scanner, independent AI eligibility checks and Historical Market Replay. Strategies 1–5 retain their own strategy-specific candle rules.")

current = get_global_settings() or {}
for strategy_key in (
    "strategy_1_enabled",
    "strategy_2_enabled",
    "strategy_3_enabled",
    "strategy_4_enabled",
    "strategy_5_enabled",
):
    current.setdefault(strategy_key, True)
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
    st.subheader("15-minute opening candle pattern filter")
    bullish_15m_pattern_enabled = st.toggle(
        "Require bullish 15-minute candle pattern",
        value=bool(current.get("bullish_15m_pattern_enabled", True)),
        help="After the gain and volume filters, keep only a bullish first 15-minute candle with a small upper wick (at most 25% of body) and lower wick (at most 75% of body). Turn OFF to disable this extra filter.",
    )
    st.caption("Pattern: green candle body, very small upper wick; a lower wick is allowed within the configured ratio.")

    st.subheader("15-minute opening candle volume filter")
    min_opening_15m_volume = st.number_input(
        "Minimum 15-minute candle volume", min_value=0, max_value=1000000000,
        value=int(current["min_opening_15m_volume"]), step=1000,
        help="A stock is added to the main dashboard only when its completed 09:15–09:30 15-minute candle volume is strictly greater than this value. Missing volume is excluded.",
    )
    st.divider()
    st.subheader("Strategy controls")
    st.caption("Turn a strategy OFF to stop its live monitor, replay detector and historical backtest from running. All five are ON by default.")
    strategy_col1, strategy_col2 = st.columns(2)
    with strategy_col1:
        strategy_1_enabled = st.toggle("Strategy 1 · Opening Range", value=current["strategy_1_enabled"], help="Opening-range breakout setup.")
        strategy_2_enabled = st.toggle("Strategy 2 · Fibonacci Reversal", value=current["strategy_2_enabled"], help="Fibonacci sweep and reclaim setup.")
        strategy_5_enabled = st.toggle("Strategy 5 · Opening Candle High/Low Breakout", value=current["strategy_5_enabled"], help="Independent 15-minute and 1-hour opening candle ranges. BUY only after a later completed candle closes above the opening high.")
    with strategy_col2:
        strategy_3_enabled = st.toggle("Strategy 3 · Price Action Bullish Reversal", value=current["strategy_3_enabled"], help="Support rejection, structure shift and retest setup.")
        strategy_4_enabled = st.toggle("Strategy 4 · Box Range Breakout + Retest", value=current["strategy_4_enabled"], help="Consolidation box breakout and retest setup.")
    st.subheader("Intraday Gain Agent")
    intraday_15m_gain_agent_enabled = st.toggle(
        "Enable Intraday Gain Agent",
        value=bool(current.get("intraday_15m_gain_agent_enabled", True)),
        help="Scans only fully completed candles on the agent timeframe selected below and sends Telegram alerts for gain-range matches.",
    )
    intraday_agent_timeframe = st.radio(
        "Agent timeframe (independent of the project analysis timeframe)",
        options=list(AGENT_TIMEFRAME_OPTIONS),
        index=list(AGENT_TIMEFRAME_OPTIONS).index(current.get("intraday_gain_agent_timeframe", "15m")),
        horizontal=True,
        format_func=lambda value: {"15m": "15 Minutes", "1h": "1 Hour"}[value],
    )
    st.caption("This agent uses Yahoo Finance and runs independently of the project core scanner and Strategies 1–5. Unfinished candles are never evaluated.")
    agent_gain_col1, agent_gain_col2 = st.columns(2)
    with agent_gain_col1:
        intraday_agent_min_gain = st.number_input(
            "Agent minimum gain (%)", min_value=0.0, max_value=100.0,
            value=float(current.get("intraday_15m_gain_agent_min_pct", 3.0)), step=0.5,
            help="Dedicated lower gain threshold used only by the Intraday Gain Agent.",
        )
    with agent_gain_col2:
        intraday_agent_max_gain = st.number_input(
            "Agent maximum gain (%)", min_value=0.0, max_value=100.0,
            value=float(current.get("intraday_15m_gain_agent_max_pct", 9.0)), step=0.5,
            help="Dedicated upper gain threshold used only by the Intraday Gain Agent.",
        )
    gain_mode_label = st.selectbox(
        "Gain calculation method",
        options=["Open-to-Close", "Low-to-High"],
        index=0 if current["gain_mode"] == "open_close" else 1,
    )
    submitted = st.form_submit_button("💾 Save Global Settings", type="primary", width="stretch")

if submitted:
    if minimum > maximum:
        st.error("Minimum gain cannot exceed maximum gain.")
    else:
        try:
            saved = save_global_settings(
                timeframe, minimum, maximum,
                "open_close" if gain_mode_label == "Open-to-Close" else "low_high",
                {
                    "strategy_1_enabled": strategy_1_enabled,
                    "strategy_2_enabled": strategy_2_enabled,
                    "strategy_3_enabled": strategy_3_enabled,
                    "strategy_4_enabled": strategy_4_enabled,
                    "strategy_5_enabled": strategy_5_enabled,
                },
                min_opening_15m_volume=min_opening_15m_volume,
                bullish_15m_pattern_enabled=bullish_15m_pattern_enabled,
                intraday_15m_gain_agent_enabled=intraday_15m_gain_agent_enabled,
                intraday_15m_gain_agent_min_pct=intraday_agent_min_gain,
                intraday_15m_gain_agent_max_pct=intraday_agent_max_gain,
                intraday_gain_agent_timeframe=intraday_agent_timeframe,
            )
            st.success("Global settings saved. The selected agent timeframe applies only to the Intraday Gain Agent; project core analysis settings remain separate.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save settings: {exc}")

st.divider()
st.subheader("Active application settings")
a, b, c, d = st.columns(4)
a.metric("Analysis timeframe", {"5m": "5 Minutes", "15m": "15 Minutes", "1h": "1 Hour"}[current["timeframe"]])
b.metric("Minimum gain", f"{current['min_gain_pct']:.1f}%")
c.metric("Maximum gain", f"{current['max_gain_pct']:.1f}%")
d.metric("Minimum 15m volume", f"{current['min_opening_15m_volume']:,}")
st.subheader("Strategy status")
status_cols = st.columns(5)
for column, key, label in zip(
    status_cols,
    ("strategy_1_enabled", "strategy_2_enabled", "strategy_3_enabled", "strategy_4_enabled", "strategy_5_enabled"),
    ("Opening Range", "Fibonacci Reversal", "Price Action Reversal", "Box Range", "Opening High/Low Breakout"),
):
    column.metric(label, "ON" if current[key] else "OFF")
st.caption(f"The Intraday Gain Agent is set to {current.get('intraday_gain_agent_timeframe', '15m')} and uses its own dedicated gain range. This setting does not change the project analysis timeframe or Strategies 1–5.")
