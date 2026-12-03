from database import get_app_setting, set_app_setting

TIMEFRAME_OPTIONS = ("5m", "15m", "1h")
DEFAULT_SELECTED_TIMEFRAMES = ("15m",)

# Shared interval mappings used by charting and candle-data providers.
YFINANCE_INTERVALS = {"5m": "5m", "15m": "15m", "1h": "60m"}
TIMEFRAME_MINUTES = {"5m": 5, "15m": 15, "1h": 60}

def get_selected_timeframes():
    """Return exactly one timeframe saved in Global Settings.

    Older app versions could leave comma-separated values behind. Normalize
    those legacy values to one timeframe so the scanner can never fan out.
    """
    raw = str(get_app_setting("pattern_selected_timeframes", "15m")).strip()
    requested = [part.strip() for part in raw.split(",") if part.strip() in TIMEFRAME_OPTIONS]
    selected = requested[-1] if requested else "15m"
    # Persist the normalized single value so all app components share it.
    if raw != selected:
        set_app_setting("pattern_selected_timeframes", selected)
    return (selected,)

def get_bullish_manipulation_pattern_enabled():
    raw = str(get_app_setting("bullish_manipulation_pattern_enabled", "1")).strip().lower()
    return raw not in {"0", "false", "off", "no"}

def set_bullish_manipulation_pattern_enabled(enabled):
    set_app_setting("bullish_manipulation_pattern_enabled", "1" if bool(enabled) else "0")
    return get_bullish_manipulation_pattern_enabled()

def get_market_fall_manipulation_pattern_enabled():
    raw = str(get_app_setting("market_fall_manipulation_pattern_enabled", "1")).strip().lower()
    return raw not in {"0", "false", "off", "no"}

def set_market_fall_manipulation_pattern_enabled(enabled):
    set_app_setting("market_fall_manipulation_pattern_enabled", "1" if bool(enabled) else "0")
    return get_market_fall_manipulation_pattern_enabled()

def get_both_patterns_enabled():
    raw = str(get_app_setting("both_patterns_enabled", "0")).strip().lower()
    return raw not in {"0", "false", "off", "no"}

def set_both_patterns_enabled(enabled):
    set_app_setting("both_patterns_enabled", "1" if bool(enabled) else "0")
    return get_both_patterns_enabled()

def get_enabled_pattern_scanners():
    if get_both_patterns_enabled():
        return {"bullish": True, "market_fall": True}
    return {
        "bullish": get_bullish_manipulation_pattern_enabled(),
        "market_fall": get_market_fall_manipulation_pattern_enabled(),
    }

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
        "bullish_15m_pattern_enabled": get_bullish_manipulation_pattern_enabled(),
        "bullish_manipulation_pattern_enabled": get_bullish_manipulation_pattern_enabled(),
        "market_fall_manipulation_pattern_enabled": get_market_fall_manipulation_pattern_enabled(),
        "both_patterns_enabled": get_both_patterns_enabled(),
        "intraday_15m_gain_agent_enabled": False,
        "intraday_gain_agent_timeframe": "15m",
        "intraday_15m_gain_agent_min_pct": 3.0,
        "intraday_15m_gain_agent_max_pct": 9.0,
    }

def save_global_settings(selected_timeframes, pattern_enabled=None, market_fall_pattern_enabled=None, both_patterns_enabled=None, *args, **kwargs):
    selected = [selected_timeframes] if isinstance(selected_timeframes, str) else list(selected_timeframes or [])
    selected = [tf for tf in TIMEFRAME_OPTIONS if tf in selected]
    if len(selected) != 1:
        raise ValueError("Select exactly one candle timeframe.")
    set_app_setting("pattern_selected_timeframes", selected[0])
    if pattern_enabled is not None:
        set_bullish_manipulation_pattern_enabled(pattern_enabled)
    if market_fall_pattern_enabled is not None:
        set_market_fall_manipulation_pattern_enabled(market_fall_pattern_enabled)
    if both_patterns_enabled is not None:
        set_both_patterns_enabled(both_patterns_enabled)
    return get_global_settings()
