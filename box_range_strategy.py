from datetime import datetime

STRATEGY_NAME = "Strategy 4 · Box Range Breakout + Retest"


def detect_box_range_breakout(candles, min_box_candles=3, max_box_candles=6, touch_tolerance=0.15, min_box_pct=0.15, max_box_pct=3.0):
    rows = sorted(candles, key=lambda item: item["timestamp"])
    if len(rows) < min_box_candles + 2:
        return None
    for retest_index in range(len(rows) - 1, min_box_candles, -1):
        retest = rows[retest_index]
        if float(retest["close"]) <= float(retest["open"]):
            continue
        for breakout_index in range(retest_index - 1, min_box_candles - 1, -1):
            breakout = rows[breakout_index]
            if float(breakout["close"]) <= float(breakout["open"]):
                continue
            for box_size in range(min_box_candles, min(max_box_candles, breakout_index) + 1):
                box = rows[breakout_index - box_size:breakout_index]
                if len(box) != box_size:
                    continue
                box_high = max(float(item["high"]) for item in box)
                box_low = min(float(item["low"]) for item in box)
                height = box_high - box_low
                if height <= 0 or box_low <= 0:
                    continue
                box_pct = height / box_low * 100
                if not min_box_pct <= box_pct <= max_box_pct:
                    continue
                tolerance = height * touch_tolerance
                upper_touches = sum(float(item["high"]) >= box_high - tolerance for item in box)
                lower_touches = sum(float(item["low"]) <= box_low + tolerance for item in box)
                if upper_touches < 2 or lower_touches < 2:
                    continue
                if float(breakout["close"]) <= box_high or float(breakout["high"]) <= box_high:
                    continue
                if float(retest["low"]) > box_high + tolerance:
                    continue
                if float(retest["low"]) < box_high - tolerance:
                    continue
                if float(retest["close"]) <= box_high:
                    continue
                if float(retest["low"]) >= float(retest["close"]):
                    continue
                stop = min(float(retest["low"]), box_high - tolerance)
                entry = float(retest["close"])
                if stop >= entry:
                    continue
                return {
                    "signal_time": retest["timestamp"],
                    "breakout_time": breakout["timestamp"],
                    "box_start_time": box[0]["timestamp"],
                    "box_end_time": box[-1]["timestamp"],
                    "box_high": box_high,
                    "box_low": box_low,
                    "box_height": height,
                    "upper_touches": upper_touches,
                    "lower_touches": lower_touches,
                    "entry_price": entry,
                    "stop_price": stop,
                    "target_price": entry + 2.0 * (entry - stop),
                    "retest_low": float(retest["low"]),
                    "breakout_close": float(breakout["close"]),
                    "box_candles": box_size,
                }
    return None


def backtest_box_range_breakout(candles, target_r=2.0):
    if target_r <= 0:
        raise ValueError("target_r must be positive")
    rows = sorted(candles, key=lambda item: item["timestamp"])
    signal = detect_box_range_breakout(rows)
    if not signal:
        return None
    signal_index = next((i for i, item in enumerate(rows) if item["timestamp"] == signal["signal_time"]), None)
    if signal_index is None:
        return None
    entry = float(signal["entry_price"])
    stop = float(signal["stop_price"])
    risk = entry - stop
    target = entry + target_r * risk
    exit_price = float(rows[-1]["close"])
    exit_time = rows[-1]["timestamp"]
    outcome = "End of session"
    stop_hit = False
    target_hit = False
    for candle in rows[signal_index + 1:]:
        low = float(candle["low"])
        high = float(candle["high"])
        if low <= stop and high >= target:
            exit_price = stop
            exit_time = candle["timestamp"]
            outcome = "Stop first (same-candle ambiguity)"
            stop_hit = True
            break
        if low <= stop:
            exit_price = stop
            exit_time = candle["timestamp"]
            outcome = "Stop hit"
            stop_hit = True
            break
        if high >= target:
            exit_price = target
            exit_time = candle["timestamp"]
            outcome = "Target hit"
            target_hit = True
            break
    realized_r = (exit_price - entry) / risk if risk > 0 else 0.0
    return {
        **signal,
        "entry_price": entry,
        "stop_price": stop,
        "target_price": target,
        "exit_price": exit_price,
        "exit_time": exit_time,
        "outcome": outcome,
        "return_pct": (exit_price - entry) / entry * 100 if entry else 0.0,
        "realized_r": realized_r,
        "stop_hit": stop_hit,
        "target_hit": target_hit,
    }
