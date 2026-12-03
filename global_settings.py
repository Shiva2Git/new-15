from database import get_app_setting, set_app_setting

TIMEFRAME_OPTIONS = ("5m", "15m", "1h")
DEFAULT_SELECTED_TIMEFRAMES = ("5m", "15m", "1h")

# Shared interval mappings used by charting and candle-data providers.
YFINANCE_INTERVALS = {"5m": "5m", "15m": "15m", "1h": "60m"}
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60}

def get_selected_timeframes():
    raw = get_app_setting("pattern_selected_timeframes", ",".join(DEFAULT_SELECTED_TIMEFRAMES))
    selected = tuple(x.strip() for x in str(raw).split(",") if x.strip() in TIMEFRAME_OPTIONS)
    return tuple(tf for tf in TIMEFRAME_OPTIONS if tf in selected) or DEFAULT_SELECTED_TIMEFRAMES

def get_global_settings():
    selected = get_selected_timeframes()
    flags = {key: str(get_app_setting(key, "1")).strip().lower() not in {"0","false","off","no"}
             for key in ("strategy_1_enabled","strategy_2_enabled","strategy_3_enabled","strategy_5_enabled")}
    try:
        minimum = float(get_app_setting("global_min_gain_pct", "3.0"))
        maximum = float(get_app_setting("global_max_gain_pct", "9.0"))
        min_volume = int(get_app_setting("global_min_opening_15m_volume", "10000"))
    except (TypeError, ValueError):
        minimum, maximum, min_volume = 3.0, 9.0, 10000
    gain_mode = "open_close"
    return {
        **flags, "selected_timeframes": selected, "timeframes": selected,
        "timeframe": selected[0], "timeframe_minutes": {"5m":5,"15m":15,"1h":60}[selected[0]],
        "yfinance_interval": {"5m":"5m","15m":"15m","1h":"60m"}[selected[0]],
        "min_gain_pct": minimum, "max_gain_pct": maximum, "gain_mode": gain_mode,
        "min_opening_15m_volume": min_volume,
        "bullish_15m_pattern_enabled": True,
        "intraday_15m_gain_agent_enabled": False,
        "intraday_gain_agent_timeframe": "15m",
        "intraday_15m_gain_agent_min_pct": 3.0,
        "intraday_15m_gain_agent_max_pct": 9.0,
    }

def save_global_settings(selected_timeframes, min_gain_pct=None, max_gain_pct=None, *args, **kwargs):
    selected = [selected_timeframes] if isinstance(selected_timeframes, str) else list(selected_timeframes or [])
    selected = [tf for tf in TIMEFRAME_OPTIONS if tf in selected]
    if not selected:
        raise ValueError("Select at least one timeframe.")
    current = get_global_settings()
    minimum = current["min_gain_pct"] if min_gain_pct is None else float(min_gain_pct)
    maximum = current["max_gain_pct"] if max_gain_pct is None else float(max_gain_pct)
    if minimum < 0 or maximum < 0:
        raise ValueError("Gain values cannot be negative.")
    if minimum > maximum:
        raise ValueError("Minimum gain cannot be greater than maximum gain.")
    set_app_setting("pattern_selected_timeframes", ",".join(selected))
    set_app_setting("global_min_gain_pct", minimum)
    set_app_setting("global_max_gain_pct", maximum)
    set_app_setting("opening_gain_mode", "open_close")
    return get_global_settings()
