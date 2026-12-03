from datetime import datetime

MIN_CONFIDENCE = 75
MAX_ENTRY_DISTANCE_PCT = 1.5
MAX_CANDLES = 24


def _parse_timestamp(value):
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp


def build_replay_stock_payload(symbol, company, gain_pct, visible_candles, current_timestamp):
    rows = sorted(
        [row for row in visible_candles if row["timestamp"] <= current_timestamp],
        key=lambda row: row["timestamp"],
    )[-MAX_CANDLES:]
    if len(rows) < 4 or rows[-1]["timestamp"] != current_timestamp:
        return None
    return {
        "symbol": str(symbol).strip().upper(),
        "company": str(company or symbol),
        "opening_gain_pct": float(gain_pct),
        "gain_mode": "open_close",
        "candles": [{
            "timestamp": row["timestamp"].isoformat(),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": int(row.get("volume", 0) or 0),
        } for row in rows],
    }


def build_replay_timeframe_payload(symbol, company, gain_pct, visible_1h, visible_15m, visible_5m, replay_cutoff, analysis_timeframe="15m", gain_mode="open_close"):
    from multi_timeframe import build_replay_timeframe_payload as build
    return build(symbol, company, gain_pct, visible_1h, visible_15m, visible_5m, replay_cutoff, analysis_timeframe, gain_mode)

def validate_replay_candidate(candidate, stock, current_timestamp):
    if not isinstance(candidate, dict):
        return None, "AI candidate is not an object."
    symbol = str(candidate.get("symbol", "")).strip().upper()
    if symbol != str(stock.get("symbol", "")).strip().upper():
        return None, "Returned symbol does not match the replay-selected stock."
    if str(candidate.get("decision", "")).upper() != "BUY":
        return None, "AI classified this stock as WATCH or NO_TRADE."
    try:
        confidence = int(candidate.get("confidence"))
        reversal_time = _parse_timestamp(candidate["reversal_candle_time"])
        entry = float(candidate["entry_price"])
        stop = float(candidate["stop_loss"])
        target_1 = float(candidate["target_1"])
        target_2 = float(candidate["target_2"])
    except (TypeError, ValueError, KeyError):
        return None, "AI response is missing valid confidence, timestamp or price fields."
    if confidence < MIN_CONFIDENCE:
        return None, f"Confidence below {MIN_CONFIDENCE}%."
    if stock.get("timeframes"):
        latest_5m = (stock.get("timeframes") or {}).get("5m") or []
        expected_trigger = _parse_timestamp(latest_5m[-1]["timestamp"]) if latest_5m else None
        if reversal_time != expected_trigger:
            return None, "Candidate is not confirmed on the latest completed 5M trigger candle."
    elif reversal_time != current_timestamp:
        return None, "Candidate is not confirmed on the current replay candle; future or delayed signals are rejected."
    if not (0 < stop < entry < target_1 <= target_2):
        return None, "Entry, stop and targets do not form a valid long setup."
    timeframes = stock.get("timeframes") or {}
    if timeframes:
        candles_1h = timeframes.get("1h") or []
        candles_15m = timeframes.get("15m") or []
        candles_5m = timeframes.get("5m") or []
        if len(candles_1h) < 6 or len(candles_15m) < 4 or len(candles_5m) < 6:
            return None, "Replay requires sufficient completed 1H, 15M and 5M candle history."
        latest = candles_5m[-1]
        latest_time = _parse_timestamp(latest["timestamp"])
        latest_close = float(latest["close"])
        from datetime import timedelta
        if latest_time + timedelta(minutes=5) != current_timestamp:
            return None, "Latest completed 5M candle does not end at the replay clock."
        allowed_times = {_parse_timestamp(item["timestamp"]) for item in candles_5m}
    else:
        candles = stock.get("candles") or []
        if not candles:
            return None, "No visible replay candles were supplied."
        latest = candles[-1]
        latest_time = _parse_timestamp(latest["timestamp"])
        latest_close = float(latest["close"])
        if latest_time != current_timestamp:
            return None, "Latest supplied candle does not match the replay clock."
        allowed_times = {_parse_timestamp(item["timestamp"]) for item in candles}
    if latest_close <= stop:
        return None, "Latest completed close has already invalidated the proposed stop."
    if latest_close <= 0 or abs(latest_close / entry - 1) * 100 > MAX_ENTRY_DISTANCE_PCT:
        return None, "Current replay price has moved too far from the proposed entry."
    evidence = candidate.get("evidence_candle_times") or []
    if not evidence:
        return None, "Evidence candle timestamps are missing."
    try:
        evidence_times = [_parse_timestamp(item) for item in evidence]
    except (TypeError, ValueError):
        return None, "Evidence candle timestamps are invalid."
    if any(item not in allowed_times for item in evidence_times):
        return None, "Evidence includes a candle that was not visible in completed 5M data."
    rationale = str(candidate.get("rationale", "")).strip()
    invalidation = str(candidate.get("invalidation", "")).strip()
    trend_structure = str(candidate.get("trend_structure", "")).strip()
    pullback_zone = str(candidate.get("pullback_zone", "")).strip()
    trigger_evidence = str(candidate.get("trigger_evidence", "")).strip()
    if not rationale or not invalidation:
        return None, "Rationale or invalidation explanation is missing."
    if not trend_structure or not pullback_zone or not trigger_evidence:
        return None, "Bullish structure, pullback zone, and current trigger evidence are required for a BUY."
    return {
        "symbol": symbol,
        "confidence": confidence,
        "reversal_type": str(candidate.get("reversal_type", "Bullish pullback"))[:100],
        "trend_structure": trend_structure[:350],
        "pullback_zone": pullback_zone[:350],
        "trigger_evidence": trigger_evidence[:350],
        "reversal_candle_time": reversal_time.isoformat(),
        "evidence_candle_times": [item.isoformat() for item in evidence_times[:6]],
        "entry_price": entry,
        "stop_loss": stop,
        "target_1": target_1,
        "target_2": target_2,
        "latest_close": latest_close,
        "rationale": rationale[:1000],
        "invalidation": invalidation[:400],
    }, None
