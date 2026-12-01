from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
TIMEFRAME_LABELS = {5: "5m", 15: "15m", 60: "1h"}


def _local_stamp(value):
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def _normalize(rows, trade_date):
    normalized = []
    for row in rows or []:
        try:
            stamp = _local_stamp(row["timestamp"])
            if stamp.date() != trade_date:
                continue
            normalized.append({
                "timestamp": stamp,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": int(float(row.get("volume", 0) or 0)),
            })
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return sorted(normalized, key=lambda item: item["timestamp"])


def aggregate_5m_candles(candles_5m, timeframe_minutes=15, as_of=None, trade_date=None):
    """Aggregate complete NSE-session 5m candles into aligned 5m, 15m or 1h bars."""
    timeframe_minutes = int(timeframe_minutes)
    if timeframe_minutes not in TIMEFRAME_LABELS:
        raise ValueError("Reference timeframe must be 5, 15 or 60 minutes.")
    if as_of is not None:
        as_of = _local_stamp(as_of)
    if trade_date is None:
        if as_of is not None:
            trade_date = as_of.date()
        else:
            first_row = next(iter(candles_5m or []), None)
            if first_row is None:
                return []
            trade_date = _local_stamp(first_row["timestamp"]).date()

    session_start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    session_end = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
    completed = []
    for row in _normalize(candles_5m, trade_date):
        stamp = row["timestamp"]
        if stamp < session_start or stamp >= session_end:
            continue
        elapsed = int((stamp - session_start).total_seconds() // 60)
        if elapsed % 5:
            continue
        if as_of is not None and stamp + timedelta(minutes=5) > as_of:
            continue
        completed.append(row)

    group_size = timeframe_minutes // 5
    grouped = {}
    for row in completed:
        elapsed = int((row["timestamp"] - session_start).total_seconds() // 60)
        bucket_index = elapsed // timeframe_minutes
        bucket_start = session_start + timedelta(minutes=bucket_index * timeframe_minutes)
        grouped.setdefault(bucket_start, []).append(row)

    bars = []
    for bucket_start in sorted(grouped):
        rows = sorted(grouped[bucket_start], key=lambda item: item["timestamp"])
        expected_times = [
            bucket_start + timedelta(minutes=5 * index)
            for index in range(group_size)
        ]
        if [row["timestamp"] for row in rows] != expected_times:
            continue
        bars.append({
            "timestamp": bucket_start,
            "open": float(rows[0]["open"]),
            "high": max(float(row["high"]) for row in rows),
            "low": min(float(row["low"]) for row in rows),
            "close": float(rows[-1]["close"]),
            "volume": sum(int(row.get("volume", 0) or 0) for row in rows),
        })
    return bars


def simulate_opening_close_break(
    symbol,
    company,
    candles_5m,
    candles_15m=None,
    simulated_now=None,
    reference_timeframe_minutes=15,
):
    """Replay the selected-timeframe opening reference, 5m close trigger and retention rule.

    candles_15m remains an optional compatibility argument for older callers; all
    reference and retention bars are now built from the same 5m source data.
    """
    if simulated_now is None:
        raise ValueError("simulated_now is required.")
    simulated_now = _local_stamp(simulated_now)
    trade_date = simulated_now.date()
    timeframe_minutes = int(reference_timeframe_minutes)
    if timeframe_minutes not in TIMEFRAME_LABELS:
        raise ValueError("reference_timeframe_minutes must be 5, 15 or 60.")
    timeframe_label = TIMEFRAME_LABELS[timeframe_minutes]
    first_start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    first_end = first_start + timedelta(minutes=timeframe_minutes)
    second_start = first_end
    third_start = first_end + timedelta(minutes=timeframe_minutes)
    third_end = third_start + timedelta(minutes=timeframe_minutes)

    bars_5m_all = _normalize(candles_5m, trade_date)
    completed_5m = [
        row for row in bars_5m_all
        if row["timestamp"] + timedelta(minutes=5) <= simulated_now
    ]
    confirmation_5m = [row for row in completed_5m if row["timestamp"] >= first_end]
    reference_bars = aggregate_5m_candles(
        bars_5m_all, timeframe_minutes, as_of=simulated_now, trade_date=trade_date
    )
    by_start = {row["timestamp"]: row for row in reference_bars}
    first = by_start.get(first_start)
    base = {
        "symbol": str(symbol).upper(),
        "company": str(company or symbol),
        "reference_timeframe": timeframe_label,
        "reference_timeframe_minutes": timeframe_minutes,
        "first_reference_close": None,
        "second_reference_close": None,
        "third_reference_close": None,
        "first_15m_close": None,
        "second_15m_close": None,
        "third_15m_close": None,
        "buy_candle_time": None,
        "buy_candle_close": None,
        "filter_status": f"WAITING_FOR_FIRST_{timeframe_label.upper()}",
        "status": "WAITING",
        "completed_5m_candles": completed_5m,
        "completed_reference_candles": reference_bars,
    }
    if first is None:
        return base

    first_close = float(first["close"])
    second = by_start.get(second_start)
    third = by_start.get(third_start)
    buy_candle = next(
        (row for row in confirmation_5m if float(row["close"]) > first_close),
        None,
    )
    second_close = float(second["close"]) if second else None
    third_close = float(third["close"]) if third else None
    base.update({
        "first_reference_close": first_close,
        "second_reference_close": second_close,
        "third_reference_close": third_close,
        "first_15m_close": first_close,
        "second_15m_close": second_close,
        "third_15m_close": third_close,
        "buy_candle_time": buy_candle["timestamp"] if buy_candle else None,
        "buy_candle_close": float(buy_candle["close"]) if buy_candle else None,
    })

    if simulated_now >= third_end:
        if second is None or third is None:
            base["filter_status"] = "INCOMPLETE_DATA"
        elif second_close > first_close or third_close > first_close:
            base["filter_status"] = "RETAINED"
        else:
            base["filter_status"] = "REMOVED"
    else:
        base["filter_status"] = "PENDING"

    if buy_candle:
        base["status"] = "BUY CONDITION MET"
    elif base["filter_status"] == "REMOVED":
        base["status"] = "REMOVED · NO BUY"
    elif base["filter_status"] == "RETAINED":
        base["status"] = "RETAINED · NO 5M BUY YET"
    elif base["filter_status"] == "INCOMPLETE_DATA":
        base["status"] = "DATA INCOMPLETE"
    elif base["filter_status"].startswith("WAITING_FOR_FIRST_"):
        base["status"] = f"WAITING FOR FIRST {timeframe_label.upper()}"
    else:
        base["status"] = "WAITING FOR CONFIRMATION"
    return base
