from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)


def _stamp(row):
    value = row["timestamp"]
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST)


def normalize_rows(rows, trade_date=None):
    normalized = []
    for row in rows or []:
        try:
            stamp = _stamp(row)
            if trade_date is not None and stamp.date() != trade_date:
                continue
            item = dict(row)
            item["timestamp"] = stamp
            for key in ("open", "high", "low", "close"):
                item[key] = float(item[key])
            item["volume"] = int(float(item.get("volume", 0) or 0))
            normalized.append(item)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return sorted(normalized, key=lambda item: item["timestamp"])


def aggregate_to_timeframe(candles, timeframe_minutes):
    source = normalize_rows(candles)
    if timeframe_minutes == 15:
        return source
    if timeframe_minutes != 60:
        raise ValueError("Only 15-minute and 1-hour candles are supported.")
    grouped = {}
    for row in source:
        stamp = row["timestamp"]
        if stamp.time().replace(tzinfo=None) < SESSION_OPEN or stamp.time().replace(tzinfo=None) >= time(15, 30):
            continue
        elapsed = int((stamp - datetime.combine(stamp.date(), SESSION_OPEN, tzinfo=IST)).total_seconds() // 60)
        bucket = (elapsed // 60) * 60
        start = datetime.combine(stamp.date(), SESSION_OPEN, tzinfo=IST) + timedelta(minutes=bucket)
        grouped.setdefault(start, []).append(row)
    output = []
    for start, rows in sorted(grouped.items()):
        rows = sorted(rows, key=lambda item: item["timestamp"])
        if len(rows) != 4 or any(row["timestamp"] != start + timedelta(minutes=15 * i) for i, row in enumerate(rows)):
            continue
        output.append({
            "timestamp": start,
            "open": float(rows[0]["open"]),
            "high": max(float(row["high"]) for row in rows),
            "low": min(float(row["low"]) for row in rows),
            "close": float(rows[-1]["close"]),
            "volume": sum(int(row.get("volume", 0) or 0) for row in rows),
        })
    return output


def detect_opening_candle_high_breakout(
    candles, timeframe_minutes, now=None, trade_date=None, confirmation_candles=None
):
    if timeframe_minutes not in (15, 60):
        raise ValueError("timeframe_minutes must be 15 or 60.")
    opening_rows = normalize_rows(candles, trade_date)
    confirmation_rows = normalize_rows(
        candles if confirmation_candles is None else confirmation_candles,
        trade_date,
    )
    if now is not None:
        current = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
        confirmation_rows = [
            row for row in confirmation_rows
            if row["timestamp"] + timedelta(minutes=5) <= current
        ]
    for day in sorted({row["timestamp"].date() for row in opening_rows}):
        opening_start = datetime.combine(day, SESSION_OPEN, tzinfo=IST)
        opening = next((row for row in opening_rows if row["timestamp"] == opening_start), None)
        if opening is None or float(opening["high"]) <= float(opening["low"]):
            continue
        opening_end = opening_start + timedelta(minutes=timeframe_minutes)
        # The 15m setup uses its closing price as the breakout level.
        # Preserve the existing 1h opening-high rule independently.
        breakout_level = float(opening["close"] if timeframe_minutes == 15 else opening["high"])
        for candle in confirmation_rows:
            close = float(candle["close"])
            candle_open = float(candle["open"])
            if (
                candle["timestamp"] >= opening_end
                and close > breakout_level
                and close > candle_open
            ):
                return {
                    "timeframe": "15m" if timeframe_minutes == 15 else "1h",
                    "timeframe_minutes": timeframe_minutes,
                    "confirmation_timeframe": "5m",
                    "opening_candle_time": opening_start,
                    "opening_candle_end": opening_end,
                    "opening_high": float(opening["high"]),
                    "opening_close": float(opening["close"]),
                    "breakout_level": breakout_level,
                    "breakout_level_type": "close" if timeframe_minutes == 15 else "high",
                    "opening_low": float(opening["low"]),
                    "breakout_candle_time": candle["timestamp"],
                    "breakout_open": candle_open,
                    "breakout_high": float(candle["high"]),
                    "breakout_low": float(candle["low"]),
                    "breakout_close": close,
                    "entry_price": close,
                    "stop_price": float(opening["low"]),
                }
    return None



def backtest_opening_candle_high_breakout(candles, timeframe_minutes, target_r=2.0, trade_date=None):
    rows = normalize_rows(candles, trade_date)
    signal = detect_opening_candle_high_breakout(rows, timeframe_minutes, trade_date=trade_date)
    if not signal:
        return None
    risk = float(signal["entry_price"]) - float(signal["stop_price"])
    if risk <= 0:
        return None
    target = float(signal["entry_price"]) + float(target_r) * risk
    signal_index = next(
        (index for index, row in enumerate(rows) if row["timestamp"] == signal["breakout_candle_time"]),
        None,
    )
    if signal_index is None:
        return None
    exit_price = float(rows[-1]["close"])
    exit_time = rows[-1]["timestamp"]
    outcome = "OPEN"
    for candle in rows[signal_index + 1:]:
        stop_hit = float(candle["low"]) <= float(signal["stop_price"])
        target_hit = float(candle["high"]) >= target
        if stop_hit and target_hit:
            exit_price, exit_time, outcome = float(signal["stop_price"]), candle["timestamp"], "LOSS"
            break
        if stop_hit:
            exit_price, exit_time, outcome = float(signal["stop_price"]), candle["timestamp"], "LOSS"
            break
        if target_hit:
            exit_price, exit_time, outcome = target, candle["timestamp"], "WIN"
            break
    realized_r = (exit_price - float(signal["entry_price"])) / risk
    return {
        **signal,
        "target_price": target,
        "exit_price": exit_price,
        "exit_time": exit_time,
        "outcome": outcome,
        "realized_r": realized_r,
        "return_pct": (exit_price - float(signal["entry_price"])) / float(signal["entry_price"]) * 100.0,
    }
