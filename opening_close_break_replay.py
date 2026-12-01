from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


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


def simulate_opening_close_break(symbol, company, candles_5m, candles_15m, simulated_now):
    """Pure historical replay of the live 5m-close / first-15m-close rule."""
    simulated_now = _local_stamp(simulated_now)
    trade_date = simulated_now.date()
    first_start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    second_start = first_start + timedelta(minutes=15)
    third_start = first_start + timedelta(minutes=30)
    first_end = first_start + timedelta(minutes=15)

    bars_5m = _normalize(candles_5m, trade_date)
    bars_15m = _normalize(candles_15m, trade_date)
    completed_15m = {
        row["timestamp"]: row for row in bars_15m
        if row["timestamp"] + timedelta(minutes=15) <= simulated_now
    }
    completed_5m = [
        row for row in bars_5m
        if row["timestamp"] >= first_end
        and row["timestamp"] + timedelta(minutes=5) <= simulated_now
    ]
    first = completed_15m.get(first_start)

    base = {
        "symbol": str(symbol).upper(),
        "company": str(company or symbol),
        "first_15m_close": None,
        "second_15m_close": None,
        "third_15m_close": None,
        "buy_candle_time": None,
        "buy_candle_close": None,
        "filter_status": "WAITING_FOR_FIRST_15M",
        "status": "WAITING",
        "completed_5m_candles": completed_5m,
    }
    if first is None:
        return base

    first_close = float(first["close"])
    second = completed_15m.get(second_start)
    third = completed_15m.get(third_start)
    buy_candle = next((row for row in completed_5m if float(row["close"]) > first_close), None)

    base.update({
        "first_15m_close": first_close,
        "second_15m_close": float(second["close"]) if second else None,
        "third_15m_close": float(third["close"]) if third else None,
        "buy_candle_time": buy_candle["timestamp"] if buy_candle else None,
        "buy_candle_close": float(buy_candle["close"]) if buy_candle else None,
    })

    if simulated_now >= third_start + timedelta(minutes=15):
        if second is None or third is None:
            base["filter_status"] = "INCOMPLETE_DATA"
        elif float(second["close"]) > first_close or float(third["close"]) > first_close:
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
    elif base["filter_status"] == "WAITING_FOR_FIRST_15M":
        base["status"] = "WAITING FOR FIRST 15M"
    else:
        base["status"] = "WAITING FOR CONFIRMATION"
    return base
