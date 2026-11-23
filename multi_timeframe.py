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


def aggregate_1h_from_15m(rows, cutoff, limit=36):
    cutoff = _stamp(cutoff)
    groups = {}
    for row in rows or []:
        try:
            stamp = _stamp(row["timestamp"])
            if stamp > cutoff or stamp + timedelta(minutes=15) > cutoff:
                continue
            minutes = stamp.hour * 60 + stamp.minute - (9 * 60 + 15)
            if minutes < 0:
                continue
            bucket = minutes // 60
            groups.setdefault(bucket, []).append((stamp, row))
        except (KeyError, TypeError, ValueError):
            continue
    result = []
    for bucket in sorted(groups):
        items = sorted(groups[bucket], key=lambda pair: pair[0])
        if len(items) != 4:
            continue
        candles = [item[1] for item in items]
        result.append({
            "timestamp": items[0][0].isoformat(),
            "open": float(candles[0]["open"]),
            "high": max(float(item["high"]) for item in candles),
            "low": min(float(item["low"]) for item in candles),
            "close": float(candles[-1]["close"]),
            "volume": sum(int(item.get("volume", 0) or 0) for item in candles),
        })
    return result[-limit:]


def build_timeframe_payload(symbol, company, gain_pct, candles_1h, candles_15m, candles_5m, cutoff):
    cutoff = _stamp(cutoff)
    h1 = _clean_rows(candles_1h, cutoff, 60, 48)
    m15 = _clean_rows(candles_15m, cutoff, 15, 48)
    m5 = _clean_rows(candles_5m, cutoff, 5, 72)
    if not h1 or not m15 or not m5:
        return None
    return {
        "symbol": str(symbol).strip().upper(),
        "company": str(company or symbol),
        "opening_gain_pct": float(gain_pct),
        "gain_mode": "open_close",
        "timeframes": {"1h": h1, "15m": m15, "5m": m5},
    }


def build_replay_timeframe_payload(symbol, company, gain_pct, candles_15m, candles_5m, cutoff):
    h1 = aggregate_1h_from_15m(candles_15m, cutoff)
    return build_timeframe_payload(
        symbol, company, gain_pct, h1, candles_15m, candles_5m, cutoff
    )
