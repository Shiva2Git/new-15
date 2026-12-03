from database import get_app_setting, set_app_setting

TIMEFRAME_OPTIONS = ("5m", "15m", "1h")
DEFAULT_SELECTED_TIMEFRAMES = ("15m",)
YFINANCE_INTERVALS = {"5m": "5m", "15m": "15m", "1h": "60m"}
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60}

def get_selected_timeframes():
    raw = str(get_app_setting("selected_timeframe", "15m")).strip()
    selected = raw if raw in TIMEFRAME_OPTIONS else "15m"
    if raw != selected:
        set_app_setting("selected_timeframe", selected)
    return (selected,)

def get_global_settings():
    flags = {
        key: str(get_app_setting(key, "1")).strip().lower() not in {"0", "false", "off", "no"}
        for key in ("strategy_1_enabled", "strategy_2_enabled", "strategy_3_enabled", "strategy_5_enabled")
    }
    try:
        minimum = float(get_app_setting("global_min_gain_pct", "3.0"))
        maximum = float(get_app_setting("global_max_gain_pct", "9.0"))
        min_volume = int(get_app_setting("global_min_opening_15m_volume", "10000"))
    except (TypeError, ValueError):
        minimum, maximum, min_volume = 3.0, 9.0, 10000
    selected = get_selected_timeframes()
    return {
        **flags, "selected_timeframes": selected, "timeframes": selected,
        "timeframe": selected[0], "timeframe_minutes": TIMEFRAME_MINUTES[selected[0]],
        "yfinance_interval": YFINANCE_INTERVALS[selected[0]],
        "min_gain_pct": minimum, "max_gain_pct": maximum,
        "gain_mode": "open_close", "min_opening_15m_volume": min_volume,
    }

def save_global_settings(
    strategy_1_enabled=None, strategy_2_enabled=None, strategy_3_enabled=None,
    strategy_5_enabled=None, min_gain_pct=None, max_gain_pct=None,
    min_opening_15m_volume=None, selected_timeframe=None, **kwargs,
):
    if min_gain_pct is not None and max_gain_pct is not None and float(min_gain_pct) > float(max_gain_pct):
        raise ValueError("Minimum gain cannot exceed maximum gain.")
    values = {
        "strategy_1_enabled": strategy_1_enabled,
        "strategy_2_enabled": strategy_2_enabled,
        "strategy_3_enabled": strategy_3_enabled,
        "strategy_5_enabled": strategy_5_enabled,
        "global_min_gain_pct": min_gain_pct,
        "global_max_gain_pct": max_gain_pct,
        "global_min_opening_15m_volume": min_opening_15m_volume,
    }
    for key, value in values.items():
        if value is not None:
            set_app_setting(key, str(value))
    if selected_timeframe is not None:
        if selected_timeframe not in TIMEFRAME_OPTIONS:
            raise ValueError("Select a supported timeframe.")
        set_app_setting("selected_timeframe", selected_timeframe)
    return get_global_settings()
