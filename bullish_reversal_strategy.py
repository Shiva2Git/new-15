from datetime import datetime, time
from zoneinfo import ZoneInfo

from opening_range_strategy import is_opening_gain_eligible, opening_candle_gain_pct

IST = ZoneInfo("Asia/Kolkata")
SESSION_START = time(9, 15)
SESSION_END = time(15, 30)
STRUCTURE_LOOKBACK = 3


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


def _candle_range(row):
    return max(float(row["high"]) - float(row["low"]), 0.0)


def _is_bearish_structure(rows):
    if len(rows) < STRUCTURE_LOOKBACK:
        return False
    recent = rows[-STRUCTURE_LOOKBACK:]
    return all(
        float(recent[index]["high"]) < float(recent[index - 1]["high"])
        and float(recent[index]["low"]) < float(recent[index - 1]["low"])
        for index in range(1, len(recent))
    )


def _rejection_candle(row, support, tolerance):
    open_price = float(row["open"])
    close = float(row["close"])
    low = float(row["low"])
    candle_range = _candle_range(row)
    body = abs(close - open_price)
    lower_wick = max(min(open_price, close) - low, 0.0)
    close_location = (close - low) / candle_range if candle_range else 0.0
    return (
        close > open_price
        and low <= support + tolerance
        and lower_wick >= max(body * 0.75, tolerance)
        and close_location >= 0.55
    )


def detect_bullish_reversal_breakout(candles, target_date=None, eligibility_candle=None):
    rows = _session_candles(candles, target_date)
    for session_date in sorted({row["timestamp"].date() for row in rows}):
        session = [row for row in rows if row["timestamp"].date() == session_date]
        opening = next(
            (row for row in session if row["timestamp"].time().replace(tzinfo=None) == SESSION_START),
            None,
        )
        if opening is None or not is_opening_gain_eligible(eligibility_candle):
            continue

        for rejection_index in range(STRUCTURE_LOOKBACK + 1, len(session) - 2):
            context = session[rejection_index - STRUCTURE_LOOKBACK:rejection_index]
            if not _is_bearish_structure(context):
                continue

            support = min(float(row["low"]) for row in context)
            average_range = sum(_candle_range(row) for row in context) / len(context)
            tolerance = max(float(session[rejection_index]["close"]) * 0.001, average_range * 0.15)
            rejection = session[rejection_index]
            if not _rejection_candle(rejection, support, tolerance):
                continue

            rejection_low = float(rejection["low"])
            structure_shift = None
            breakout_level = None
            retest = None

            for shift_index in range(rejection_index + 1, len(session) - 1):
                shift = session[shift_index]
                if min(float(row["low"]) for row in session[rejection_index + 1:shift_index + 1]) <= rejection_low:
                    break
                swing_rows = session[max(1, shift_index - STRUCTURE_LOOKBACK):shift_index]
                if len(swing_rows) < STRUCTURE_LOOKBACK:
                    continue
                candidate_level = max(float(row["high"]) for row in swing_rows)
                if float(shift["close"]) > candidate_level and float(shift["close"]) > float(shift["open"]):
                    structure_shift = shift
                    breakout_level = candidate_level
                    shift_index_found = shift_index
                    break

            if structure_shift is None:
                continue

            for retest_index in range(shift_index_found + 1, len(session)):
                candidate = session[retest_index]
                if float(candidate["low"]) <= rejection_low:
                    break
                retest_tolerance = max(breakout_level * 0.001, average_range * 0.15)
                candle_range = _candle_range(candidate)
                close_location = (
                    (float(candidate["close"]) - float(candidate["low"])) / candle_range
                    if candle_range else 0.0
                )
                if (
                    float(candidate["low"]) <= breakout_level + retest_tolerance
                    and float(candidate["low"]) >= breakout_level - retest_tolerance
                    and float(candidate["close"]) > breakout_level
                    and float(candidate["close"]) > float(candidate["open"])
                    and close_location >= 0.55
                ):
                    retest = candidate
                    break

            if retest is None:
                continue

            prior_volumes = [
                float(row["volume"])
                for row in session[max(0, retest_index - 5):retest_index]
                if row.get("volume") is not None and float(row["volume"]) > 0
            ]
            retest_volume = retest.get("volume")
            volume_available = (
                retest_volume is not None and float(retest_volume) > 0 and len(prior_volumes) >= 3
            )
            relative_volume = (
                float(retest_volume) / (sum(prior_volumes) / len(prior_volumes))
                if volume_available else None
            )
            retest_range = _candle_range(retest)
            retest_body = max(float(retest["close"]) - float(retest["open"]), 0.0)
            retest_close_location = (
                (float(retest["close"]) - float(retest["low"])) / retest_range
                if retest_range else 0.0
            )
            displacement = (
                retest_body >= average_range * 0.35 and retest_close_location >= 0.65
            )
            factors = {
                "bearish_structure": True,
                "support_rejection": True,
                "bullish_structure_shift": True,
                "breakout_retest_hold": True,
                "bullish_retest_close": True,
                "retest_displacement": bool(displacement),
                "retest_volume_expansion": bool(relative_volume is not None and relative_volume >= 1.2),
            }
            score = sum(factors.values())
            maximum = 7 if volume_available else 6
            return {
                "trade_date": session_date,
                "eligibility_candle_gain_pct": opening_candle_gain_pct(eligibility_candle),
                "support_level": support,
                "rejection_candle_time": rejection["timestamp"],
                "rejection_low": rejection_low,
                "structure_shift_time": structure_shift["timestamp"],
                "structure_shift_close": float(structure_shift["close"]),
                "breakout_level": float(breakout_level),
                "retest_candle_time": retest["timestamp"],
                "retest_low": float(retest["low"]),
                "retest_close": float(retest["close"]),
                "entry_level": float(retest["close"]),
                "invalidation_level": rejection_low,
                "confirmation_candle_time": retest["timestamp"],
                "confirmation_candle_number": retest_index + 1,
                "bars_from_rejection_to_entry": retest_index - rejection_index,
                "relative_breakout_volume": round(relative_volume, 3) if relative_volume is not None else None,
                "quality_score": score,
                "quality_max_score": maximum,
                "quality_label": "STRONG" if score >= 6 else "DEVELOPING" if score >= 4 else "EARLY",
                "quality_factors": factors,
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
    entry_index = next(
        (index for index, row in enumerate(session) if row["timestamp"] == signal["confirmation_candle_time"]),
        None,
    )
    if entry_index is None:
        return None

    entry = float(signal["entry_level"])
    stop = float(signal["invalidation_level"])
    risk = entry - stop
    if risk <= 0:
        return None
    target = entry + risk * target_r_multiple
    tracking = session[entry_index + 1:]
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
