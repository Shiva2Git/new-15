from datetime import datetime
from statistics import median

FIB_LEVELS = (0.50, 0.618, 0.786)
MAX_REVERSAL_CONFIRMATION_BARS = 4
SWING_LOOKBACK = 5
DISPLACEMENT_LOOKBACK = 8
DISPLACEMENT_BODY_MULTIPLIER = 1.25


def calculate_fib_levels(impulse_low, impulse_high):
    low = float(impulse_low)
    high = float(impulse_high)
    if high <= low:
        raise ValueError("The opening impulse high must be greater than its low.")
    price_range = high - low
    return {ratio: round(high - price_range * ratio, 4) for ratio in FIB_LEVELS}


def detect_bullish_sweeps(candle, fib_levels):
    candle_low = float(candle["low"])
    candle_close = float(candle["close"])
    swept = [
        (ratio, float(price))
        for ratio, price in fib_levels.items()
        if candle_low < float(price) and candle_close > float(price)
    ]
    details = [{"ratio": ratio, "price": price} for ratio, price in sorted(swept)]
    return [
        {
            "fib_ratio": ratio,
            "fib_price": price,
            "swept_levels": details,
            "candle_time": candle["timestamp"],
            "candle_open": float(candle["open"]),
            "candle_high": float(candle["high"]),
            "candle_low": candle_low,
            "candle_close": candle_close,
        }
        for ratio, price in sorted(swept)
    ]


def detect_bullish_sweep(candle, fib_levels):
    signals = detect_bullish_sweeps(candle, fib_levels)
    return signals[-1] if signals else None


def _body(candle):
    return abs(float(candle["close"]) - float(candle["open"]))


def _is_displacement(candles, index):
    candle = candles[index]
    body = _body(candle)
    prior_bodies = [_body(item) for item in candles[max(0, index - DISPLACEMENT_LOOKBACK):index]]
    if len(prior_bodies) < 4:
        return False, 0.0
    baseline = median(prior_bodies)
    candle_range = float(candle["high"]) - float(candle["low"])
    if baseline <= 0 or candle_range <= 0:
        return False, 0.0
    close_position = (float(candle["close"]) - float(candle["low"])) / candle_range
    ratio = body / baseline
    valid = (
        float(candle["close"]) > float(candle["open"])
        and ratio >= DISPLACEMENT_BODY_MULTIPLIER
        and close_position >= 0.65
    )
    return valid, ratio


def detect_bullish_reversals(
    candles,
    fib_levels,
    max_confirmation_bars=MAX_REVERSAL_CONFIRMATION_BARS,
    swing_lookback=SWING_LOOKBACK,
):
    rows = sorted(candles, key=lambda item: item["timestamp"])
    confirmed = []

    for index, sweep in enumerate(rows):
        if index < swing_lookback:
            continue

        prior = rows[index - swing_lookback:index]
        swing_low = min(float(item["low"]) for item in prior)
        structure_high = max(float(item["high"]) for item in prior)
        sweep_low = float(sweep["low"])
        sweep_close = float(sweep["close"])

        swept_fibs = [
            (float(ratio), float(level))
            for ratio, level in fib_levels.items()
            if sweep_low < float(level) and sweep_close > float(level)
        ]
        if not swept_fibs or not (sweep_low < swing_low and sweep_close > swing_low):
            continue

        for confirm_index in range(index + 1, min(len(rows), index + max_confirmation_bars + 1)):
            candidate = rows[confirm_index]
            candidate_low = float(candidate["low"])
            if candidate_low <= sweep_low:
                break

            close = float(candidate["close"])
            if close <= structure_high or close <= float(candidate["open"]):
                continue

            displacement, body_ratio = _is_displacement(rows, confirm_index)
            if not displacement:
                continue

            ratio, level = max(swept_fibs, key=lambda item: item[0])
            confirmed.append({
                "fib_ratio": ratio,
                "fib_price": level,
                "sweep_time": sweep["timestamp"],
                "sweep_open": float(sweep["open"]),
                "sweep_high": float(sweep["high"]),
                "sweep_low": sweep_low,
                "sweep_close": sweep_close,
                "swept_swing_low": swing_low,
                "structure_break_level": structure_high,
                "candle_time": candidate["timestamp"],
                "candle_open": float(candidate["open"]),
                "candle_high": float(candidate["high"]),
                "candle_low": float(candidate["low"]),
                "candle_close": close,
                "confirmation_bars": confirm_index - index,
                "invalidation_price": sweep_low,
                "displacement_body_ratio": round(body_ratio, 2),
                "reclaim_confirmed": True,
                "mss_confirmed": True,
                "displacement_confirmed": True,
            })
            break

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



def backtest_bullish_reversals(candles, fib_levels, growth_target_pct=1.0):
    """Evaluate the production reversal rule with conservative candle-level exits."""
    rows = sorted(candles, key=lambda item: item["timestamp"])
    signals = detect_bullish_reversals(rows, fib_levels)
    results = []
    for signal in signals:
        confirmation_index = next(
            (i for i, candle in enumerate(rows) if candle["timestamp"] == signal["candle_time"]),
            None,
        )
        if confirmation_index is None:
            continue
        entry = float(signal["candle_close"])
        stop = float(signal["invalidation_price"])
        target = entry * (1 + float(growth_target_pct) / 100)
        tracking = rows[confirmation_index + 1:]
        exit_price = float(tracking[-1]["close"]) if tracking else entry
        exit_time = tracking[-1]["timestamp"] if tracking else signal["candle_time"]
        outcome = "End of session"
        target_hit = False
        stop_hit = False
        max_high = entry
        min_low = entry
        for candle in tracking:
            high, low = float(candle["high"]), float(candle["low"])
            max_high, min_low = max(max_high, high), min(min_low, low)
            hit_stop, hit_target = low <= stop, high >= target
            if hit_stop:
                stop_hit = True
                outcome = "Stop hit" if not hit_target else "Stop first (same-candle ambiguity)"
                exit_price, exit_time = stop, candle["timestamp"]
                break
            if hit_target:
                target_hit = True
                outcome = "Target hit"
                exit_price, exit_time = target, candle["timestamp"]
                break
        results.append({
            **signal,
            "entry_price": entry,
            "stop_price": stop,
            "target_price": target,
            "exit_price": exit_price,
            "exit_time": exit_time,
            "outcome": outcome,
            "target_hit": target_hit,
            "stop_hit": stop_hit,
            "return_pct": ((exit_price / entry) - 1) * 100 if entry else 0.0,
            "max_gain_pct": ((max_high / entry) - 1) * 100 if entry else 0.0,
            "max_drawdown_pct": ((min_low / entry) - 1) * 100 if entry else 0.0,
            "bars_to_exit": next(
                (i + 1 for i, candle in enumerate(tracking) if candle["timestamp"] == exit_time),
                0,
            ),
        })
    return results


def detect_fib_reversal_sequences(candles, fib_levels):
    """Confirm a Fibonacci sweep using the exact A/B/C/D four-candle sequence."""
    from datetime import timedelta

    rows = sorted(candles, key=lambda item: item["timestamp"])
    signals = []

    for index in range(0, len(rows) - 3):
        first, sweep, breakout, follow_through = rows[index:index + 4]
        sequence = (first, sweep, breakout, follow_through)
        timestamps = [item["timestamp"] for item in sequence]

        if any(
            current - previous != timedelta(minutes=15)
            or current.date() != previous.date()
            for previous, current in zip(timestamps, timestamps[1:])
        ):
            continue

        if detect_bullish_sweeps(first, fib_levels):
            continue

        swept = detect_bullish_sweeps(sweep, fib_levels)
        if not swept:
            continue

        sweep_low = float(sweep["low"])
        if float(breakout["low"]) <= sweep_low or float(follow_through["low"]) <= sweep_low:
            continue

        structure_high = float(first["high"])
        if float(breakout["close"]) <= structure_high:
            continue

        follow_open = float(follow_through["open"])
        follow_close = float(follow_through["close"])
        if follow_close <= follow_open or follow_close <= float(breakout["close"]):
            continue

        selected = max(swept, key=lambda item: float(item["fib_ratio"]))
        ratio = float(selected["fib_ratio"])
        level = float(selected["fib_price"])
        signals.append({
            "fib_ratio": ratio,
            "fib_price": level,
            "swept_levels": [
                {"ratio": float(item["fib_ratio"]), "price": float(item["fib_price"])}
                for item in swept
            ],
            "first_pattern_time": first["timestamp"],
            "first_pattern_high": structure_high,
            "first_pattern_low": float(first["low"]),
            "first_pattern_close": float(first["close"]),
            "sweep_time": sweep["timestamp"],
            "sweep_open": float(sweep["open"]),
            "sweep_high": float(sweep["high"]),
            "sweep_low": sweep_low,
            "sweep_close": float(sweep["close"]),
            "structure_break_level": structure_high,
            "breakout_time": breakout["timestamp"],
            "breakout_close": float(breakout["close"]),
            "candle_time": follow_through["timestamp"],
            "candle_open": follow_open,
            "candle_high": float(follow_through["high"]),
            "candle_low": float(follow_through["low"]),
            "candle_close": follow_close,
            "confirmation_bars": 2,
            "invalidation_price": sweep_low,
            "reclaim_confirmed": True,
            "mss_confirmed": True,
            "displacement_confirmed": True,
        })

    by_confirmation = {}
    for signal in signals:
        key = signal["candle_time"]
        current = by_confirmation.get(key)
        if current is None or signal["fib_ratio"] > current["fib_ratio"]:
            by_confirmation[key] = signal
    return sorted(by_confirmation.values(), key=lambda item: item["candle_time"])


def backtest_fib_reversal_sequences(candles, fib_levels, growth_target_pct=1.0):
    """Backtest the production A/B/C/D sequence using the confirmation close as entry."""
    rows = sorted(candles, key=lambda item: item["timestamp"])
    signals = detect_fib_reversal_sequences(rows, fib_levels)
    results = []

    for signal in signals:
        confirmation_index = next(
            (
                index for index, candle in enumerate(rows)
                if candle["timestamp"] == signal["candle_time"]
            ),
            None,
        )
        if confirmation_index is None:
            continue

        day = signal["candle_time"].date()
        session = [row for row in rows if row["timestamp"].date() == day]
        session_index = next(
            (index for index, candle in enumerate(session)
             if candle["timestamp"] == signal["candle_time"]),
            None,
        )
        if session_index is None:
            continue

        entry = float(signal["candle_close"])
        stop = float(signal["invalidation_price"])
        risk = entry - stop
        if risk <= 0:
            continue

        target = entry * (1 + float(growth_target_pct) / 100)
        tracking = session[session_index + 1:]
        exit_price = float(tracking[-1]["close"]) if tracking else entry
        exit_time = tracking[-1]["timestamp"] if tracking else signal["candle_time"]
        outcome = "End of session"
        target_hit = False
        stop_hit = False
        max_high = entry
        min_low = entry
        bars_to_exit = len(tracking)

        for offset, candle in enumerate(tracking):
            high = float(candle["high"])
            low = float(candle["low"])
            max_high = max(max_high, high)
            min_low = min(min_low, low)
            hit_stop = low <= stop
            hit_target = high >= target

            if hit_stop:
                stop_hit = True
                outcome = "Stop first (same-candle ambiguity)" if hit_target else "Stop hit"
                exit_price = stop
                exit_time = candle["timestamp"]
                bars_to_exit = offset + 1
                break

            if hit_target:
                target_hit = True
                outcome = "Target hit"
                exit_price = target
                exit_time = candle["timestamp"]
                bars_to_exit = offset + 1
                break

        results.append({
            **signal,
            "entry_price": entry,
            "stop_price": stop,
            "target_price": target,
            "exit_price": exit_price,
            "exit_time": exit_time,
            "outcome": outcome,
            "target_hit": target_hit,
            "stop_hit": stop_hit,
            "return_pct": ((exit_price / entry) - 1) * 100 if entry else 0.0,
            "max_gain_pct": ((max_high / entry) - 1) * 100 if entry else 0.0,
            "max_drawdown_pct": ((min_low / entry) - 1) * 100 if entry else 0.0,
            "bars_to_exit": bars_to_exit,
        })

    return results
