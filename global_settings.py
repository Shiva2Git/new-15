from database import get_app_setting, set_app_setting

TIMEFRAME_OPTIONS = ("5m", "15m", "1h")
AGENT_TIMEFRAME_OPTIONS = ("15m", "1h")
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60}
YFINANCE_INTERVALS = {"5m": "5m", "15m": "15m", "1h": "60m"}
DEFAULT_SETTINGS = {
    "analysis_timeframe": "15m",
    "min_gain_pct": 3.0,
    "max_gain_pct": 9.0,
    "min_opening_15m_volume": 10000,
    "bullish_15m_pattern_enabled": True,
    "gain_mode": "open_close",
    "strategy_1_enabled": True,
    "strategy_2_enabled": True,
    "strategy_3_enabled": True,
    "strategy_4_enabled": True,
    "strategy_5_enabled": True,
    "intraday_15m_gain_agent_enabled": True,
    "intraday_gain_agent_timeframe": "15m",
    "intraday_15m_gain_agent_min_pct": 3.0,
    "intraday_15m_gain_agent_max_pct": 9.0,
}


def get_global_settings():
    timeframe = str(get_app_setting("global_analysis_timeframe", DEFAULT_SETTINGS["analysis_timeframe"])).strip().lower()
    if timeframe not in TIMEFRAME_OPTIONS:
        timeframe = DEFAULT_SETTINGS["analysis_timeframe"]
    try:
        minimum = float(get_app_setting("global_min_gain_pct", DEFAULT_SETTINGS["min_gain_pct"]))
    except (TypeError, ValueError):
        minimum = DEFAULT_SETTINGS["min_gain_pct"]
    try:
        maximum = float(get_app_setting("global_max_gain_pct", DEFAULT_SETTINGS["max_gain_pct"]))
    except (TypeError, ValueError):
        maximum = DEFAULT_SETTINGS["max_gain_pct"]
    try:
        min_opening_15m_volume = int(get_app_setting("global_min_opening_15m_volume", DEFAULT_SETTINGS["min_opening_15m_volume"]))
    except (TypeError, ValueError):
        min_opening_15m_volume = DEFAULT_SETTINGS["min_opening_15m_volume"]
    if min_opening_15m_volume < 0:
        min_opening_15m_volume = DEFAULT_SETTINGS["min_opening_15m_volume"]
    gain_mode = str(get_app_setting("opening_gain_mode", DEFAULT_SETTINGS["gain_mode"])).strip().lower()
    if gain_mode not in {"open_close", "low_high"}:
        gain_mode = DEFAULT_SETTINGS["gain_mode"]
    if not 0 <= minimum <= 100:
        minimum = DEFAULT_SETTINGS["min_gain_pct"]
    if not 0 <= maximum <= 100 or maximum < minimum:
        maximum = max(DEFAULT_SETTINGS["max_gain_pct"], minimum)
    strategy_flags = {
        key: str(get_app_setting(key, "1")).strip().lower() not in {"0", "false", "off", "no"}
        for key in ("strategy_1_enabled", "strategy_2_enabled", "strategy_3_enabled", "strategy_4_enabled", "strategy_5_enabled")
    }
    intraday_15m_gain_agent_enabled = str(get_app_setting("intraday_15m_gain_agent_enabled", "1")).strip().lower() not in {"0", "false", "off", "no"}
    intraday_gain_agent_timeframe = str(get_app_setting("intraday_gain_agent_timeframe", DEFAULT_SETTINGS["intraday_gain_agent_timeframe"])).strip().lower()
    if intraday_gain_agent_timeframe not in AGENT_TIMEFRAME_OPTIONS:
        intraday_gain_agent_timeframe = DEFAULT_SETTINGS["intraday_gain_agent_timeframe"]
    try:
        agent_minimum = float(get_app_setting(
            "intraday_15m_gain_agent_min_pct",
            DEFAULT_SETTINGS["intraday_15m_gain_agent_min_pct"],
        ))
    except (TypeError, ValueError):
        agent_minimum = DEFAULT_SETTINGS["intraday_15m_gain_agent_min_pct"]
    try:
        agent_maximum = float(get_app_setting(
            "intraday_15m_gain_agent_max_pct",
            DEFAULT_SETTINGS["intraday_15m_gain_agent_max_pct"],
        ))
    except (TypeError, ValueError):
        agent_maximum = DEFAULT_SETTINGS["intraday_15m_gain_agent_max_pct"]
    if not 0 <= agent_minimum <= 100:
        agent_minimum = DEFAULT_SETTINGS["intraday_15m_gain_agent_min_pct"]
    if not 0 <= agent_maximum <= 100 or agent_maximum < agent_minimum:
        agent_maximum = max(DEFAULT_SETTINGS["intraday_15m_gain_agent_max_pct"], agent_minimum)
    bullish_15m_pattern_enabled = str(
        get_app_setting("bullish_15m_pattern_enabled", "1")
    ).strip().lower() not in {"0", "false", "off", "no"}
    return {
        **strategy_flags,
        "timeframe": timeframe,
        "timeframe_minutes": TIMEFRAME_MINUTES[timeframe],
        "yfinance_interval": YFINANCE_INTERVALS[timeframe],
        "min_gain_pct": minimum,
        "max_gain_pct": maximum,
        "min_opening_15m_volume": min_opening_15m_volume,
        "bullish_15m_pattern_enabled": bullish_15m_pattern_enabled,
        "intraday_15m_gain_agent_enabled": intraday_15m_gain_agent_enabled,
        "intraday_gain_agent_timeframe": intraday_gain_agent_timeframe,
        "intraday_15m_gain_agent_min_pct": agent_minimum,
        "intraday_15m_gain_agent_max_pct": agent_maximum,
        "gain_mode": gain_mode,
    }


def save_global_settings(timeframe, min_gain_pct, max_gain_pct, gain_mode="open_close", strategy_flags=None, min_opening_15m_volume=10000, bullish_15m_pattern_enabled=True, intraday_15m_gain_agent_enabled=True, intraday_15m_gain_agent_min_pct=3.0, intraday_15m_gain_agent_max_pct=9.0, intraday_gain_agent_timeframe="15m"):
    timeframe = str(timeframe).strip().lower()
    minimum = float(min_gain_pct)
    maximum = float(max_gain_pct)
    gain_mode = str(gain_mode).strip().lower()
    min_opening_15m_volume = int(min_opening_15m_volume)
    if timeframe not in TIMEFRAME_OPTIONS:
        raise ValueError("Choose 5m, 15m or 1h.")
    if not 0 <= minimum <= 100 or not 0 <= maximum <= 100:
        raise ValueError("Gain percentages must be between 0 and 100.")
    if minimum > maximum:
        raise ValueError("Minimum gain cannot exceed maximum gain.")
    if min_opening_15m_volume < 0:
        raise ValueError("Minimum 15-minute candle volume cannot be negative.")
    if gain_mode not in {"open_close", "low_high"}:
        raise ValueError("Invalid gain calculation method.")
    set_app_setting("global_analysis_timeframe", timeframe)
    set_app_setting("global_min_gain_pct", f"{minimum:.4f}")
    set_app_setting("global_max_gain_pct", f"{maximum:.4f}")
    set_app_setting("opening_gain_mode", gain_mode)
    set_app_setting("global_min_opening_15m_volume", str(min_opening_15m_volume))
    set_app_setting("bullish_15m_pattern_enabled", "1" if bool(bullish_15m_pattern_enabled) else "0")
    agent_minimum = float(intraday_15m_gain_agent_min_pct)
    agent_maximum = float(intraday_15m_gain_agent_max_pct)
    if not 0 <= agent_minimum <= 100 or not 0 <= agent_maximum <= 100:
        raise ValueError("Intraday agent gain percentages must be between 0 and 100.")
    if agent_minimum > agent_maximum:
        raise ValueError("Intraday agent minimum gain cannot exceed its maximum gain.")
    intraday_gain_agent_timeframe = str(intraday_gain_agent_timeframe).strip().lower()
    if intraday_gain_agent_timeframe not in AGENT_TIMEFRAME_OPTIONS:
        raise ValueError("Agent timeframe must be 15m or 1h.")
    set_app_setting("intraday_gain_agent_timeframe", intraday_gain_agent_timeframe)
    set_app_setting("intraday_15m_gain_agent_enabled", "1" if bool(intraday_15m_gain_agent_enabled) else "0")
    set_app_setting("intraday_15m_gain_agent_min_pct", f"{agent_minimum:.4f}")
    set_app_setting("intraday_15m_gain_agent_max_pct", f"{agent_maximum:.4f}")
    if strategy_flags is not None:
        for key in ("strategy_1_enabled", "strategy_2_enabled", "strategy_3_enabled", "strategy_4_enabled", "strategy_5_enabled"):
            if key in strategy_flags:
                set_app_setting(key, "1" if bool(strategy_flags[key]) else "0")
    return get_global_settings()
