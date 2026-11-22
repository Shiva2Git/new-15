from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
FIRST_START = time(9, 15)
SECOND_START = time(9, 30)
THIRD_START = time(9, 45)
THIRD_END = time(10, 0)
ELIGIBILITY_CANDLE_TIME = time(9, 25)
MIN_OPENING_GAIN_PCT = 3.0
MAX_OPENING_GAIN_PCT = 9.0


def opening_candle_gain_pct(first):
    if not first:
        return None
    try:
        stamp = _stamp(first)
        if stamp.time().replace(tzinfo=None) != ELIGIBILITY_CANDLE_TIME:
            return None
        first_open = float(first["open"])
        first_close = float(first["close"])
        if first_open <= 0:
            return None
        return ((first_close - first_open) / first_open) * 100.0
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def eligibility_candle_from_five_minute(candles, trade_date=None):
    for candle in candles or []:
        try:
            stamp = _stamp(candle)
            if trade_date is not None and stamp.date() != trade_date:
                continue
            if stamp.time().replace(tzinfo=None) == ELIGIBILITY_CANDLE_TIME:
                return candle
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return None


def is_opening_gain_eligible(five_minute_candle):
    gain_pct = opening_candle_gain_pct(five_minute_candle)
    return gain_pct is not None and MIN_OPENING_GAIN_PCT <= gain_pct <= MAX_OPENING_GAIN_PCT


def _stamp(candle):
    value = candle["timestamp"]
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def _session_rows(candles, trade_date=None):
    rows = []
    for candle in candles or []:
        try:
            stamp = _stamp(candle)
            if trade_date is not None and stamp.date() != trade_date:
                continue
            if FIRST_START <= stamp.time().replace(tzinfo=None) < time(15, 30):
                item = dict(candle)
                item["timestamp"] = stamp
                for key in ("open", "high", "low", "close"):
                    item[key] = float(item[key])
                item["volume"] = int(float(item.get("volume", 0) or 0))
                rows.append(item)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return sorted(rows, key=lambda item: item["timestamp"])


def _find_start(rows, target_date, start_time):
    return next(
        (
            row for row in rows
            if row["timestamp"].date() == target_date
            and row["timestamp"].time().replace(tzinfo=None) == start_time
        ),
        None,
    )


def build_opening_range_setup(first, second, eligibility_candle=None):
    if not first or not second:
        return None

    first_open = float(first["open"])
    first_high = float(first["high"])
    first_low = float(first["low"])
    first_close = float(first["close"])
    second_open = float(second["open"])
    second_high = float(second["high"])
    second_low = float(second["low"])
    second_close = float(second["close"])

    if not is_opening_gain_eligible(eligibility_candle):
        return None
    if first_high <= first_low or second_high <= second_low:
        return None
    if second_close < first_low or second_close > first_high:
        return None

    if second_close >= second_open:
        return None

    lower_wick = min(second_open, second_close) - second_low
    upper_wick = second_high - max(second_open, second_close)
    body_size = abs(second_open - second_close)
    if lower_wick <= 0 or upper_wick <= 0:
        return None
    if body_size >= min(lower_wick, upper_wick):
        return None

    return {
        "first_candle_time": _stamp(first),
        "first_open": first_open,
        "first_high": first_high,
        "first_low": first_low,
        "first_close": first_close,
        "eligibility_candle_gain_pct": opening_candle_gain_pct(eligibility_candle),
        "second_candle_time": _stamp(second),
        "second_open": second_open,
        "second_high": second_high,
        "second_low": second_low,
        "second_close": second_close,
        "range_high": second_high,
        "range_low": second_low,
        "sell_side_wick": lower_wick,
        "buy_side_wick": upper_wick,
        "second_body_size": body_size,
        "sell_side_wick_pct_of_range": (lower_wick / (second_high - second_low)) * 100,
        "buy_side_wick_pct_of_range": (upper_wick / (second_high - second_low)) * 100,
    }


def detect_opening_range_buy(candles, eligibility_candles=None):
    rows = _session_rows(candles)
    if not rows:
        return None

    session_dates = sorted({row["timestamp"].date() for row in rows})
    for session_date in session_dates:
        first = _find_start(rows, session_date, FIRST_START)
        second = _find_start(rows, session_date, SECOND_START)
        third = _find_start(rows, session_date, THIRD_START)
        setup = build_opening_range_setup(first, second, eligibility_candle_from_five_minute(eligibility_candles or [], session_date))
        if not setup or third is None or float(third["high"]) <= setup["range_high"]:
            continue
        return {
            **setup,
            "breakout_candle_time": third["timestamp"],
            "breakout_candle_open": float(third["open"]),
            "breakout_candle_high": float(third["high"]),
            "breakout_candle_low": float(third["low"]),
            "breakout_candle_close": float(third["close"]),
            "entry_level": setup["range_high"],
            "invalidation_level": setup["range_low"],
        }
    return None


def _aggregate_three_five_minute_bars(rows, target_date, start_time):
    by_time = {
        row["timestamp"]: row
        for row in rows
        if row["timestamp"].date() == target_date
    }
    start = datetime.combine(target_date, start_time, tzinfo=IST)
    stamps = [start + timedelta(minutes=offset) for offset in (0, 5, 10)]
    bars = [by_time.get(stamp) for stamp in stamps]
    if any(bar is None for bar in bars):
        return None
    return {
        "timestamp": start,
        "open": float(bars[0]["open"]),
        "high": max(float(bar["high"]) for bar in bars),
        "low": min(float(bar["low"]) for bar in bars),
        "close": float(bars[-1]["close"]),
        "volume": sum(int(bar.get("volume", 0) or 0) for bar in bars),
    }


def detect_live_opening_range_buy(five_minute_candles, now=None):
    now = now or datetime.now(IST)
    now = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    completed = []
    for row in _session_rows(five_minute_candles, now.date()):
        if row["timestamp"] + timedelta(minutes=5) <= now:
            completed.append(row)

    first = _aggregate_three_five_minute_bars(completed, now.date(), FIRST_START)
    second = _aggregate_three_five_minute_bars(completed, now.date(), SECOND_START)
    setup = build_opening_range_setup(first, second, eligibility_candle_from_five_minute(completed, now.date()))
    if not setup:
        return None

    breakout_bars = [
        row for row in completed
        if THIRD_START <= row["timestamp"].time().replace(tzinfo=None) < THIRD_END
        and float(row["high"]) > setup["range_high"]
    ]
    if not breakout_bars:
        return None

    breakout = min(breakout_bars, key=lambda row: row["timestamp"])
    return {
        **setup,
        "breakout_5m_time": breakout["timestamp"],
        "breakout_5m_open": float(breakout["open"]),
        "breakout_5m_high": float(breakout["high"]),
        "breakout_5m_low": float(breakout["low"]),
        "breakout_5m_close": float(breakout["close"]),
        "entry_level": setup["range_high"],
        "invalidation_level": setup["range_low"],
    }


def backtest_opening_range_buy(candles, target_r_multiple=2.0, eligibility_candles=None):
    target_r_multiple = float(target_r_multiple)
    if target_r_multiple <= 0:
        raise ValueError("target_r_multiple must be greater than zero.")

    rows = _session_rows(candles)
    signal = detect_opening_range_buy(rows, eligibility_candles)
    if signal is None:
        return None

    signal_date = signal["breakout_candle_time"].date()
    session = [row for row in rows if row["timestamp"].date() == signal_date]
    breakout_index = next(
        (index for index, row in enumerate(session)
         if row["timestamp"] == signal["breakout_candle_time"]),
        None,
    )
    if breakout_index is None:
        return None

    breakout = session[breakout_index]
    entry = max(float(signal["entry_level"]), float(breakout["open"]))
    stop = float(signal["invalidation_level"])
    risk = entry - stop
    if risk <= 0:
        return None
    target = entry + risk * target_r_multiple

    tracking = session[breakout_index:]
    exit_price = float(tracking[-1]["close"])
    exit_time = tracking[-1]["timestamp"]
    outcome = "End of session"
    stop_hit = False
    target_hit = False
    bars_to_exit = len(tracking)

    for offset, candle in enumerate(tracking):
        low = float(candle["low"])
        high = float(candle["high"])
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
