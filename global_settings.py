from database import get_app_setting, set_app_setting

MIN_PRICE = 150.0
MAX_PRICE = 3000.0
MIN_VOLUME = 20000


def get_global_settings():
    return {
        "timeframe": "15m",
        "min_price": MIN_PRICE,
        "max_price": MAX_PRICE,
        "min_volume": MIN_VOLUME,
        "impulse_min_body_to_range": float(get_app_setting("impulse_min_body_to_range", "0.60")),
        "impulse_max_each_wick_to_range": float(get_app_setting("impulse_max_each_wick_to_range", "0.20")),
        "pause_max_body_to_range": float(get_app_setting("pause_max_body_to_range", "0.40")),
        "pause_max_each_wick_to_range": float(get_app_setting("pause_max_each_wick_to_range", "0.30")),
    }


def save_global_settings(
    impulse_min_body_to_range=None,
    impulse_max_each_wick_to_range=None,
    pause_max_body_to_range=None,
    pause_max_each_wick_to_range=None,
):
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
