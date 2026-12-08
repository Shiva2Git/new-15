from __future__ import annotations

from typing import Any

import pandas as pd


DEFAULT_FILTERS = {
    "impulse_min_body_to_range": 0.60,
    "impulse_max_each_wick_to_range": 0.20,
    "pause_max_body_to_range": 0.40,
    "pause_max_each_wick_to_range": 0.30,
}


def _normalise_candles(candles: Any) -> list[dict[str, float]]:
    if isinstance(candles, pd.DataFrame):
        frame = candles.copy()
        frame.columns = [str(column).strip().lower() for column in frame.columns]
        records = frame.tail(3).to_dict("records")
    elif isinstance(candles, (list, tuple)):
        records = list(candles)[-3:]
    else:
        return []

    output = []
    for record in records:
        if not isinstance(record, dict):
            return []
        values = {}
        for key in ("open", "high", "low", "close"):
            try:
                value = float(record.get(key, record.get(key.title())))
            except (TypeError, ValueError):
                return []
            if not pd.notna(value):
                return []
            values[key] = value
        if values["high"] < max(values["open"], values["close"]):
            return []
        if values["low"] > min(values["open"], values["close"]):
            return []
        if values["high"] <= values["low"]:
            return []
        output.append(values)
    return output


def _validated_filters(filters: dict[str, float] | None) -> dict[str, float]:
    values = dict(DEFAULT_FILTERS)
    if filters:
        for key in values:
            if key in filters:
                value = float(filters[key])
                if not 0 <= value <= 1:
                    raise ValueError(f"{key} must be between 0 and 1.")
                values[key] = value
    return values


def _measure(candle: dict[str, float]) -> dict[str, float]:
    candle_range = candle["high"] - candle["low"]
    body = abs(candle["close"] - candle["open"])
    upper_wick = candle["high"] - max(candle["open"], candle["close"])
    lower_wick = min(candle["open"], candle["close"]) - candle["low"]
    return {
        "range": candle_range,
        "body": body,
        "body_ratio": body / candle_range,
        "upper_wick": upper_wick,
        "lower_wick": lower_wick,
        "upper_wick_ratio": upper_wick / candle_range,
        "lower_wick_ratio": lower_wick / candle_range,
        "bullish": candle["close"] > candle["open"],
        "bearish": candle["close"] < candle["open"],
    }


def _filter_reason(metrics: dict[str, float], role: str, filters: dict[str, float]) -> str | None:
    if role == "impulse":
        if metrics["body_ratio"] < filters["impulse_min_body_to_range"]:
            return "BODY_RATIO_BELOW_IMPULSE_MIN"
        wick_limit = filters["impulse_max_each_wick_to_range"]
    else:
        if metrics["body_ratio"] > filters["pause_max_body_to_range"]:
            return "BODY_RATIO_ABOVE_PAUSE_MAX"
        wick_limit = filters["pause_max_each_wick_to_range"]

    if metrics["upper_wick_ratio"] > wick_limit:
        return "UPPER_WICK_ABOVE_MAX"
    if metrics["lower_wick_ratio"] > wick_limit:
        return "LOWER_WICK_ABOVE_MAX"
    return None


def detect_bullish_impulse_pause(candles: Any, filters: dict[str, float] | None = None) -> dict[str, Any]:
    """C1 is a strong bullish impulse; C2/C3 are small-body, small-wick pause candles."""
    active = _validated_filters(filters)
    normalised = _normalise_candles(candles)
    if len(normalised) != 3:
        return {"matched": False, "rejection_code": "INVALID_CANDLES",
                "rejected_candle": None, "reason": "Exactly three valid candles are required."}

    metrics = [_measure(candle) for candle in normalised]
    if not metrics[0]["bullish"]:
        return {"matched": False, "rejection_code": "C1_NOT_BULLISH",
                "rejected_candle": 1, "reason": "Candle 1 must be bullish.", "metrics": metrics}

    reason = _filter_reason(metrics[0], "impulse", active)
    if reason:
        return {"matched": False, "rejection_code": reason, "rejected_candle": 1,
                "reason": "Candle 1 does not satisfy the configured impulse body/wick limits.",
                "metrics": metrics}

    for index, candle_metrics in ((2, metrics[1]), (3, metrics[2])):
        reason = _filter_reason(candle_metrics, "pause", active)
        if reason:
            return {"matched": False, "rejection_code": reason, "rejected_candle": index,
                    "reason": f"Candle {index} does not satisfy the configured pause body/wick limits.",
                    "metrics": metrics}
        if candle_metrics["body"] >= metrics[0]["body"]:
            return {"matched": False, "rejection_code": f"C{index}_BODY_NOT_SMALLER_THAN_C1",
                    "rejected_candle": index,
                    "reason": f"Candle {index} real body must remain smaller than Candle 1.",
                    "metrics": metrics}

    directions = [
        "bullish",
        "bullish" if metrics[1]["bullish"] else "bearish" if metrics[1]["bearish"] else "neutral",
        "bullish" if metrics[2]["bullish"] else "bearish" if metrics[2]["bearish"] else "neutral",
    ]
    return {"matched": True, "rejection_code": None, "rejected_candle": None,
            "reason": "Strong bullish impulse followed by two candles within configured pause limits.",
            "metrics": metrics, "candle_directions": directions}


def detect_bullish_breakout_combinations(
    candles: Any,
    max_consolidation: int = 5,
    filters: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Find 1-3 strong bullish impulse candles, 1-5 filtered pauses, then a close breakout."""
    if not isinstance(candles, pd.DataFrame) or candles.empty:
        return []
    active = _validated_filters(filters)
    max_consolidation = max(1, min(int(max_consolidation), 5))
    frame = candles.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    required = ("open", "high", "low", "close")
    if any(column not in frame.columns for column in required):
        return []

    rows = []
    for timestamp, raw in frame.iterrows():
        try:
            candle = {key: float(raw[key]) for key in required}
        except (TypeError, ValueError):
            continue
        if not all(pd.notna(value) for value in candle.values()):
            continue
        if candle["high"] < max(candle["open"], candle["close"]):
            continue
        if candle["low"] > min(candle["open"], candle["close"]):
            continue
        if candle["high"] <= candle["low"]:
            continue
        metric = _measure(candle)
        rows.append({
            "timestamp": timestamp, **candle, "body": metric["body"],
            "metrics": metric, "bullish": metric["bullish"],
            "volume": int(raw.get("volume", 0)) if pd.notna(raw.get("volume", 0)) else 0,
        })

    found: dict[int, dict[str, Any]] = {}
    for start, first in enumerate(rows):
        if not first["bullish"] or first["body"] <= 0:
            continue
        if _filter_reason(first["metrics"], "impulse", active):
            continue
        reference_close = first["close"]
        reference_body = first["body"]

        for impulse_count in (1, 2, 3):
            impulse_end = start + impulse_count
            impulse = rows[start:impulse_end]
            if len(impulse) != impulse_count or not all(item["bullish"] for item in impulse):
                continue
            if any(_filter_reason(item["metrics"], "impulse", active) for item in impulse):
                continue

            pause_rows = []
            for index in range(impulse_end, len(rows)):
                current = rows[index]
                previous_close = rows[index - 1]["close"]
                if (1 <= len(pause_rows) <= max_consolidation
                        and previous_close <= reference_close
                        and current["close"] > reference_close):
                    def serialise(item):
                        stamp = item["timestamp"]
                        return {
                            "timestamp": stamp.isoformat() if hasattr(stamp, "isoformat") else str(stamp),
                            "open": item["open"], "high": item["high"], "low": item["low"],
                            "close": item["close"], "volume": item["volume"],
                            "body_ratio": item["metrics"]["body_ratio"],
                            "upper_wick_ratio": item["metrics"]["upper_wick_ratio"],
                            "lower_wick_ratio": item["metrics"]["lower_wick_ratio"],
                        }

                    candidate = {
                        "combination": impulse_count, "impulse_count": impulse_count,
                        "consolidation_count": len(pause_rows),
                        "reference_price": reference_close,
                        "reference_time": first["timestamp"].isoformat(),
                        "signal_time": current["timestamp"].isoformat(),
                        "price": current["close"], "volume": current["volume"],
                        "impulse_candles": [serialise(item) for item in impulse],
                        "consolidation_candles": [serialise(item) for item in pause_rows],
                        "breakout_candle": serialise(current),
                        "pattern": f"Combination {impulse_count}: {impulse_count} filtered bullish impulse candle(s), "
                                   f"{len(pause_rows)} filtered consolidation candle(s), then close above reference",
                    }
                    previous = found.get(index)
                    if previous is None or impulse_count > previous["impulse_count"]:
                        found[index] = candidate
                    break

                pause_ok = (
                    len(pause_rows) < max_consolidation
                    and current["close"] <= reference_close
                    and current["body"] < reference_body
                    and _filter_reason(current["metrics"], "pause", active) is None
                )
                if pause_ok:
                    pause_rows.append(current)
                    continue
                break

    return [found[index] for index in sorted(found)]
