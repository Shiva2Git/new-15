from database import get_app_setting, set_app_setting

TIMEFRAME_OPTIONS = ("5m", "15m", "1h")
DEFAULT_SELECTED_TIMEFRAMES = ("5m", "15m", "1h")

def get_selected_timeframes():
    raw = get_app_setting("pattern_selected_timeframes", ",".join(DEFAULT_SELECTED_TIMEFRAMES))
    selected = tuple(x.strip() for x in str(raw).split(",") if x.strip() in TIMEFRAME_OPTIONS)
    return tuple(tf for tf in TIMEFRAME_OPTIONS if tf in selected) or DEFAULT_SELECTED_TIMEFRAMES

def get_global_settings():
    selected = get_selected_timeframes()
    flags = {key: str(get_app_setting(key, "1")).strip().lower() not in {"0","false","off","no"}
             for key in ("strategy_1_enabled","strategy_2_enabled","strategy_3_enabled","strategy_4_enabled","strategy_5_enabled")}
    return {**flags, "selected_timeframes": selected, "timeframes": selected, "timeframe": selected[0]}

def save_global_settings(selected_timeframes, *args, **kwargs):
    selected = [selected_timeframes] if isinstance(selected_timeframes, str) else list(selected_timeframes or [])
    selected = [tf for tf in TIMEFRAME_OPTIONS if tf in selected]
    if not selected:
        raise ValueError("Select at least one timeframe.")
    set_app_setting("pattern_selected_timeframes", ",".join(selected))
    return get_global_settings()
