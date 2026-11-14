from datetime import datetime

FIB_LEVELS = (0.50, 0.618, 0.786)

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
