from datetime import datetime, time
from zoneinfo import ZoneInfo

from opening_range_strategy import is_opening_gain_eligible, opening_candle_gain_pct

IST = ZoneInfo("Asia/Kolkata")
SESSION_START = time(9, 15)
SESSION_END = time(15, 30)
MIN_CONFIRMATION_INDEX = 2


def _as_ist(value):
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def _session_candles(candles, target_date=None):
    rows = []
    for source in candles or []:
        try:
            row = dict(source)
            row["timestamp"] = _as_ist(row["timestamp"])
            if target_date is not None and row["timestamp"].date() != target_date:
                continue
            clock = row["timestamp"].time().replace(tzinfo=None)
            if not SESSION_START <= clock < SESSION_END:
                continue
            for key in ("open", "high", "low", "close"):
                row[key] = float(row[key])
            rows.append(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return sorted(rows, key=lambda item: item["timestamp"])


def detect_bullish_reversal_breakout(candles, target_date=None, eligibility_candle=None):
    rows = _session_candles(candles, target_date)
    dates = sorted({row["timestamp"].date() for row in rows})
    for session_date in dates:
        session = [row for row in rows if row["timestamp"].date() == session_date]
        first = next(
            (row for row in session if row["timestamp"].time().replace(tzinfo=None) == SESSION_START),
            None,
        )
        if first is None or not is_opening_gain_eligible(eligibility_candle):
            continue

        first_high = float(first["high"])
        for index in range(MIN_CONFIRMATION_INDEX, len(session)):
            candle = session[index]
            close = float(candle["close"])
            if close <= first_high or close <= float(candle["open"]):
                continue

            pattern_rows = session[1:index + 1]
            invalidation = min(
                float(first["low"]),
                *(float(row["low"]) for row in pattern_rows),
            )

            context_rows = session[max(1, index - 5):index]
            bearish_count = sum(
                float(row["close"]) < float(row["open"])
                for row in context_rows
            )
            prior_close = float(context_rows[0]["close"]) if context_rows else float(first["close"])
            selling_pressure = bearish_count >= 2 or prior_close < float(first["close"])

            base_rows = session[max(1, index - 3):index]
            first_range = max(float(first["high"]) - float(first["low"]), 0.0)
            base_range = (
                max(float(row["high"]) for row in base_rows)
                - min(float(row["low"]) for row in base_rows)
            ) if base_rows else 0.0
            consolidation_base = first_range > 0 and base_range <= first_range * 1.25

            higher_low = (
                len(base_rows) >= 2
                and float(base_rows[-1]["low"]) > float(base_rows[-2]["low"])
            )

            prior_volumes = [
                float(row["volume"])
                for row in session[max(0, index - 5):index]
                if row.get("volume") is not None and float(row["volume"]) > 0
            ]
            breakout_volume = candle.get("volume")
            volume_available = (
                breakout_volume is not None
                and float(breakout_volume) > 0
                and len(prior_volumes) >= 3
            )
            relative_volume = (
                float(breakout_volume) / (sum(prior_volumes) / len(prior_volumes))
                if volume_available else None
            )
            volume_expansion = (
                relative_volume >= 1.2 if relative_volume is not None else None
            )

            prior_bodies = [
                abs(float(row["close"]) - float(row["open"]))
                for row in session[max(0, index - 5):index]
            ]
            median_prior_body = sorted(prior_bodies)[len(prior_bodies) // 2] if prior_bodies else 0.0
            breakout_body = max(close - float(candle["open"]), 0.0)
            candle_range = max(float(candle["high"]) - float(candle["low"]), 0.0)
            close_location = (
                (close - float(candle["low"])) / candle_range
                if candle_range > 0 else 0.0
            )
            lower_wick = max(
                min(float(candle["open"]), close) - float(candle["low"]), 0.0
            )
            body_ratio = breakout_body / candle_range if candle_range > 0 else 0.0
            lower_wick_ratio = lower_wick / breakout_body if breakout_body > 0 else 0.0
            bullish_displacement = (
                breakout_body >= median_prior_body * 1.25
                and close_location >= 0.70
                and body_ratio >= 0.55
            ) if median_prior_body > 0 else (
                close_location >= 0.80 and body_ratio >= 0.65
            )

            structure_rows = session[max(1, index - 3):index]
            bearish_structure = (
                len(structure_rows) >= 3
                and float(structure_rows[-1]["high"]) < float(structure_rows[-2]["high"])
                and float(structure_rows[-2]["high"]) <= float(structure_rows[-3]["high"])
                and float(structure_rows[-1]["low"]) <= float(structure_rows[-2]["low"])
            )
            rejection_wick = lower_wick_ratio >= 0.5

            quality_factors = {
                "selling_pressure": bool(selling_pressure),
                "consolidation_base": bool(consolidation_base),
                "higher_low": bool(higher_low),
                "bearish_structure_before_reversal": bool(bearish_structure),
                "lower_wick_rejection": bool(rejection_wick),
                "bullish_displacement": bool(bullish_displacement),
                "volume_expansion": bool(volume_expansion) if volume_expansion is not None else False,
            }
            quality_score = sum(quality_factors.values())
            quality_max_score = 7 if volume_available else 6
            quality_label = (
                "STRONG" if quality_score >= 5
                else "DEVELOPING" if quality_score >= 3
                else "EARLY"
            )
            return {
                "trade_date": session_date,
                "reference_candle_time": first["timestamp"],
                "reference_open": float(first["open"]),
                "reference_high": first_high,
                "reference_low": float(first["low"]),
                "eligibility_candle_gain_pct": opening_candle_gain_pct(eligibility_candle),
                "confirmation_candle_time": candle["timestamp"],
                "confirmation_candle_open": float(candle["open"]),
                "confirmation_candle_high": float(candle["high"]),
                "confirmation_candle_low": float(candle["low"]),
                "confirmation_candle_close": close,
                "confirmation_candle_number": index + 1,
                "entry_level": close,
                "invalidation_level": invalidation,
                "bars_waited_after_third": index - MIN_CONFIRMATION_INDEX,
                "quality_score": quality_score,
                "quality_max_score": quality_max_score,
                "quality_label": quality_label,
                "quality_factors": quality_factors,
                "relative_breakout_volume": round(relative_volume, 3) if relative_volume is not None else None,
                "breakout_body_ratio": round(body_ratio, 3),
                "breakout_close_location": round(close_location, 3),
                "breakout_lower_wick_to_body": round(lower_wick_ratio, 3),
            }
    return None


def backtest_bullish_reversal_breakout(candles, target_r_multiple=2.0, target_date=None, eligibility_candle=None):
    target_r_multiple = float(target_r_multiple)
    if target_r_multiple <= 0:
        raise ValueError("target_r_multiple must be greater than zero.")

    rows = _session_candles(candles, target_date)
    signal = detect_bullish_reversal_breakout(rows, target_date, eligibility_candle)
    if signal is None:
        return None

    session = [row for row in rows if row["timestamp"].date() == signal["trade_date"]]
    breakout_index = next(
        (i for i, row in enumerate(session)
         if row["timestamp"] == signal["confirmation_candle_time"]),
        None,
    )
    if breakout_index is None:
        return None

    entry = float(signal["entry_level"])
    stop = float(signal["invalidation_level"])
    risk = entry - stop
    if risk <= 0:
        return None
    target = entry + risk * target_r_multiple
    tracking = session[breakout_index + 1:]
    exit_price = float(tracking[-1]["close"]) if tracking else entry
    exit_time = tracking[-1]["timestamp"] if tracking else signal["confirmation_candle_time"]
    outcome = "End of session"
    stop_hit = False
    target_hit = False
    bars_to_exit = len(tracking)

    for offset, candle in enumerate(tracking):
        hit_stop = float(candle["low"]) <= stop
        hit_target = float(candle["high"]) >= target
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

    return {
        **signal,
        "entry_price": entry,
        "stop_price": stop,
        "target_price": target,
        "risk_points": risk,
        "target_r_multiple": target_r_multiple,
        "exit_price": exit_price,
        "exit_time": exit_time,
        "outcome": outcome,
        "target_hit": target_hit,
        "stop_hit": stop_hit,
        "return_pct": ((exit_price / entry) - 1) * 100 if entry else 0.0,
        "realized_r": (exit_price - entry) / risk,
        "bars_to_exit": bars_to_exit,
    }
