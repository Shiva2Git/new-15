from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OHLCV_FIELDS = ("timestamp", "open", "high", "low", "close", "volume")


def _stamp(value):
    if isinstance(value, datetime):
        stamp = value
    else:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp.astimezone(IST)


def _clean_rows(rows, cutoff, interval_minutes, limit):
    cutoff = _stamp(cutoff)
    cleaned = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        try:
            stamp = _stamp(row["timestamp"])
            if stamp > cutoff or stamp + timedelta(minutes=interval_minutes) > cutoff:
                continue
            item = {
                "timestamp": stamp.isoformat(),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": int(float(row.get("volume", 0) or 0)),
            }
            if item["open"] <= 0 or item["high"] <= 0 or item["low"] <= 0 or item["close"] <= 0:
                continue
            cleaned.append(item)
        except (KeyError, TypeError, ValueError):
            continue
    cleaned.sort(key=lambda item: item["timestamp"])
    return cleaned[-limit:]



def aggregate_5m_to_15m(candles_5m, cutoff):
    """Build complete session-aligned 15m candles from three completed 5m candles."""
    cutoff = _stamp(cutoff)
    rows = _clean_rows(candles_5m, cutoff, 5, 1000)
    grouped = {}
    for row in rows:
        stamp = _stamp(row["timestamp"])
        session_open = stamp.replace(hour=9, minute=15, second=0, microsecond=0)
        elapsed = int((stamp - session_open).total_seconds() // 60)
        if elapsed < 0 or elapsed >= 375:
            continue
        bucket_start = session_open + timedelta(minutes=(elapsed // 15) * 15)
        grouped.setdefault(bucket_start, []).append(row)

    aggregated = []
    for bucket_start, items in sorted(grouped.items()):
        items.sort(key=lambda item: item["timestamp"])
        expected = [bucket_start + timedelta(minutes=offset) for offset in (0, 5, 10)]
        actual = [_stamp(item["timestamp"]) for item in items]
        if actual != expected or bucket_start + timedelta(minutes=15) > cutoff:
            continue
        aggregated.append({
            "timestamp": bucket_start.isoformat(),
            "open": items[0]["open"],
            "high": max(item["high"] for item in items),
            "low": min(item["low"] for item in items),
            "close": items[-1]["close"],
            "volume": sum(item["volume"] for item in items),
        })
    return aggregated[-48:]

def get_timeframe_readiness(candles_1h, candles_15m, candles_5m, cutoff):
    cutoff = _stamp(cutoff)
    counts = {
        "1h": len(_clean_rows(candles_1h, cutoff, 60, 48)),
        "15m": len(_clean_rows(candles_15m, cutoff, 15, 48)),
        "5m": len(_clean_rows(candles_5m, cutoff, 5, 72)),
    }
    required = {"1h": 6, "15m": 4, "5m": 6}
    missing = {
        timeframe: {"available": counts[timeframe], "required": minimum}
        for timeframe, minimum in required.items()
        if counts[timeframe] < minimum
    }
    return {
        "ready": not missing,
        "counts": counts,
        "required": required,
        "missing": missing,
    }


def build_timeframe_payload(symbol, company, gain_pct, candles_1h, candles_15m, candles_5m, cutoff, analysis_timeframe="15m", gain_mode="open_close"):
    readiness = get_timeframe_readiness(candles_1h, candles_15m, candles_5m, cutoff)
    if not readiness["ready"]:
        return None
    cutoff = _stamp(cutoff)
    h1 = _clean_rows(candles_1h, cutoff, 60, 48)
    m15 = _clean_rows(candles_15m, cutoff, 15, 48)
    m5 = _clean_rows(candles_5m, cutoff, 5, 72)
    return {
        "symbol": str(symbol).strip().upper(),
        "company": str(company or symbol),
        "opening_gain_pct": float(gain_pct),
        "analysis_timeframe": str(analysis_timeframe),
        "gain_mode": str(gain_mode),
        "timeframes": {"1h": h1, "15m": m15, "5m": m5},
    }


def build_replay_timeframe_payload(symbol, company, gain_pct, candles_1h, candles_15m, candles_5m, cutoff, analysis_timeframe="15m", gain_mode="open_close"):
    return build_timeframe_payload(
        symbol, company, gain_pct, candles_1h, candles_15m, candles_5m, cutoff, analysis_timeframe, gain_mode
    )
