from datetime import datetime

FIB_LEVELS = (0.50, 0.618, 0.786)
MAX_REVERSAL_CONFIRMATION_BARS = 4


def calculate_fib_levels(impulse_low, impulse_high):
    low = float(impulse_low)
    high = float(impulse_high)
    if high <= low:
        raise ValueError("The opening impulse high must be greater than its low.")
    price_range = high - low
    return {
        ratio: round(high - price_range * ratio, 4)
        for ratio in FIB_LEVELS
    }


def detect_bullish_sweeps(candle, fib_levels):
    candle_low = float(candle["low"])
    candle_close = float(candle["close"])
    swept = [
        (ratio, float(price))
        for ratio, price in fib_levels.items()
        if candle_low < float(price) and candle_close > float(price)
    ]
    swept_details = [
        {"ratio": ratio, "price": price}
        for ratio, price in sorted(swept, key=lambda item: item[0])
    ]
    return [
        {
            "fib_ratio": ratio,
            "fib_price": price,
            "swept_levels": swept_details,
            "candle_time": candle["timestamp"],
            "candle_open": float(candle["open"]),
            "candle_high": float(candle["high"]),
            "candle_low": candle_low,
            "candle_close": candle_close,
        }
        for ratio, price in sorted(swept, key=lambda item: item[0])
    ]


def detect_bullish_sweep(candle, fib_levels):
    signals = detect_bullish_sweeps(candle, fib_levels)
    return signals[-1] if signals else None


def detect_bullish_reversals(candles, fib_levels, max_confirmation_bars=MAX_REVERSAL_CONFIRMATION_BARS):
    rows = sorted(candles, key=lambda item: item["timestamp"])
    confirmed = []

    for ratio, level in sorted(fib_levels.items()):
        pending = None

        for index, candle in enumerate(rows):
            candle_low = float(candle["low"])
            candle_high = float(candle["high"])
            candle_open = float(candle["open"])
            candle_close = float(candle["close"])

            if pending is not None:
                age = index - pending["index"]
                if candle_low < pending["sweep_low"]:
                    pending = None
                elif age > max_confirmation_bars:
                    pending = None
                elif age >= 1 and candle_close > pending["sweep_high"] and candle_close > candle_open:
                    confirmed.append({
                        "fib_ratio": float(ratio),
                        "fib_price": float(level),
                        "sweep_time": pending["timestamp"],
                        "sweep_open": pending["sweep_open"],
                        "sweep_high": pending["sweep_high"],
                        "sweep_low": pending["sweep_low"],
                        "sweep_close": pending["sweep_close"],
                        "candle_time": candle["timestamp"],
                        "candle_open": candle_open,
                        "candle_high": candle_high,
                        "candle_low": candle_low,
                        "candle_close": candle_close,
                        "confirmation_bars": age,
                        "invalidation_price": pending["sweep_low"],
                    })
                    pending = None
                    break

            if pending is None and candle_low < float(level) and candle_close > float(level):
                pending = {
                    "index": index,
                    "timestamp": candle["timestamp"],
                    "sweep_open": float(candle["open"]),
                    "sweep_high": candle_high,
                    "sweep_low": candle_low,
                    "sweep_close": candle_close,
                }

    by_confirmation = {}
    for signal in confirmed:
        key = signal["candle_time"]
        current = by_confirmation.get(key)
        if current is None or signal["fib_ratio"] > current["fib_ratio"]:
            by_confirmation[key] = signal

    return sorted(by_confirmation.values(), key=lambda item: item["candle_time"])


def normalize_candle_rows(raw_rows, timezone):
    normalized = []
    for raw in raw_rows or []:
        if len(raw) < 6:
            continue
        timestamp = datetime.fromisoformat(str(raw[0]).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone)
        else:
            timestamp = timestamp.astimezone(timezone)
        normalized.append({
            "timestamp": timestamp,
            "open": float(raw[1]),
            "high": float(raw[2]),
            "low": float(raw[3]),
            "close": float(raw[4]),
            "volume": int(float(raw[5] or 0)),
        })
    return sorted(normalized, key=lambda item: item["timestamp"])
