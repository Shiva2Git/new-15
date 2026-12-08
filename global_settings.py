from database import get_app_setting, set_app_setting

MIN_PRICE = 150.0
MAX_PRICE = 3000.0
MIN_VOLUME = 20000
SUPPORTED_TIMEFRAMES = ("5m", "15m", "1h", "1d")


def get_global_settings():
    timeframe = str(get_app_setting("pattern_scan_timeframe", "15m")).strip().lower()
    if timeframe not in SUPPORTED_TIMEFRAMES:
        timeframe = "15m"
    return {
        "timeframe": timeframe,
        "scheduler_enabled": str(get_app_setting("pattern_scheduler_enabled", "1")).strip().lower() not in {"0", "false", "no", "off", ""},
        "min_price": MIN_PRICE,
        "max_price": MAX_PRICE,
        "min_volume": MIN_VOLUME,
        "impulse_min_body_to_range": float(get_app_setting("impulse_min_body_to_range", "0.60")),
        "impulse_max_each_wick_to_range": float(get_app_setting("impulse_max_each_wick_to_range", "0.20")),
        "pause_max_body_to_range": float(get_app_setting("pause_max_body_to_range", "0.40")),
        "pause_max_each_wick_to_range": float(get_app_setting("pause_max_each_wick_to_range", "0.30")),
    }


def save_global_settings(
    timeframe=None,
    impulse_min_body_to_range=None,
    impulse_max_each_wick_to_range=None,
    pause_max_body_to_range=None,
    pause_max_each_wick_to_range=None,
    scheduler_enabled=None,
):
    if timeframe is not None:
        timeframe = str(timeframe).strip().lower()
        if timeframe not in SUPPORTED_TIMEFRAMES:
            raise ValueError("Timeframe must be 5m, 15m, 1h, or 1d.")
        set_app_setting("pattern_scan_timeframe", timeframe)
    if scheduler_enabled is not None:
        set_app_setting("pattern_scheduler_enabled", "1" if scheduler_enabled else "0")
    values = {
        "impulse_min_body_to_range": impulse_min_body_to_range,
        "impulse_max_each_wick_to_range": impulse_max_each_wick_to_range,
        "pause_max_body_to_range": pause_max_body_to_range,
        "pause_max_each_wick_to_range": pause_max_each_wick_to_range,
    }
    for key, value in values.items():
        if value is not None:
            number = float(value)
            if not 0 <= number <= 1:
                raise ValueError(f"{key} must be between 0 and 1.")
            set_app_setting(key, str(number))
    return get_global_settings()
