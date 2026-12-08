from __future__ import annotations

from typing import Any

import pandas as pd


def _normalise_candles(candles: Any) -> list[dict[str, float]]:
    """Return the final three OHLC candles using case-insensitive column names."""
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
            raw = record.get(key, record.get(key.title()))
            try:
                value = float(raw)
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


def _measure(candle: dict[str, float]) -> dict[str, float]:
    open_price = candle["open"]
    high = candle["high"]
    low = candle["low"]
    close = candle["close"]
    candle_range = high - low
    body = abs(close - open_price)
    return {
        "range": candle_range,
        "body": body,
        "body_ratio": body / candle_range,
        "bullish": close > open_price,
        "bearish": close < open_price,
    }


def detect_bullish_impulse_pause(candles: Any) -> dict[str, Any]:
    """
    Candle 1 must be bullish. Candles 2 and 3 can be either colour, and each
    real body must be smaller than Candle 1's real body. No Fib or wick filters.
    """
    normalised = _normalise_candles(candles)
    if len(normalised) != 3:
        return {
            "matched": False,
            "rejection_code": "INVALID_CANDLES",
            "rejected_candle": None,
            "reason": "Exactly three valid candles are required.",
        }

    metrics = [_measure(candle) for candle in normalised]
    first, second, third = metrics

    if not first["bullish"]:
        return {
            "matched": False,
            "rejection_code": "C1_NOT_BULLISH",
            "rejected_candle": 1,
            "reason": "Candle 1 must be bullish.",
            "metrics": metrics,
        }

    for index, candle_metrics in ((2, second), (3, third)):
        if candle_metrics["body"] >= first["body"]:
            return {
                "matched": False,
                "rejection_code": f"C{index}_BODY_NOT_SMALLER_THAN_C1",
                "rejected_candle": index,
                "reason": f"Candle {index} body must be smaller than Candle 1's body.",
                "metrics": metrics,
            }

    directions = [
        "bullish",
        "bullish" if second["bullish"] else "bearish" if second["bearish"] else "neutral",
        "bullish" if third["bullish"] else "bearish" if third["bearish"] else "neutral",
    ]
    return {
        "matched": True,
        "rejection_code": None,
        "rejected_candle": None,
        "reason": "Bullish Candle 1 followed by two smaller-body candles of any colour.",
        "metrics": metrics,
        "candle_directions": directions,
    }



def detect_bullish_breakout_combinations(candles: Any, max_consolidation: int = 5) -> list[dict[str, Any]]:
    """
    Detect the three requested impulse/pause breakout combinations.

    A setup starts with 1, 2, or 3 consecutive bullish candles. The close of
    the first bullish candle is the fixed breakout reference. After the
    bullish impulse, require 1 to max_consolidation consecutive pause candles.
    A pause candle has a smaller real body than the first bullish candle and
    closes at or below the reference. The next completed candle triggers only
    when it closes above the reference after the preceding close was at/below it.
    """
    if not isinstance(candles, pd.DataFrame) or candles.empty:
        return []

    max_consolidation = max(1, min(int(max_consolidation), 5))
    frame = candles.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    required = ("open", "high", "low", "close")
    if any(column not in frame.columns for column in required):
        return []

    rows: list[dict[str, Any]] = []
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
        rows.append({
            "timestamp": timestamp,
            **candle,
            "body": abs(candle["close"] - candle["open"]),
            "bullish": candle["close"] > candle["open"],
            "volume": int(raw.get("volume", 0))
                       if pd.notna(raw.get("volume", 0)) else 0,
        })

    found: dict[int, dict[str, Any]] = {}
    for start in range(len(rows)):
        first = rows[start]
        if not first["bullish"] or first["body"] <= 0:
            continue

        reference_close = first["close"]
        reference_body = first["body"]

        for impulse_count in (1, 2, 3):
            impulse_end = start + impulse_count
            if impulse_end > len(rows):
                continue
            impulse = rows[start:impulse_end]
            if len(impulse) != impulse_count or not all(item["bullish"] for item in impulse):
                continue

            pause_rows: list[dict[str, Any]] = []
            for index in range(impulse_end, len(rows)):
                current = rows[index]
                previous_close = rows[index - 1]["close"]

                # A breakout must follow at least one completed pause candle
                # and cross the first bullish candle's close from at/below it.
                if (
                    1 <= len(pause_rows) <= max_consolidation
                    and previous_close <= reference_close
                    and current["close"] > reference_close
                ):
                    def serialise(item: dict[str, Any]) -> dict[str, Any]:
                        stamp = item["timestamp"]
                        stamp_text = stamp.isoformat() if hasattr(stamp, "isoformat") else str(stamp)
                        return {
                            "timestamp": stamp_text,
                            "open": item["open"],
                            "high": item["high"],
                            "low": item["low"],
                            "close": item["close"],
                            "volume": item["volume"],
                        }

                    signal_index = index
                    candidate = {
                        "combination": impulse_count,
                        "impulse_count": impulse_count,
                        "consolidation_count": len(pause_rows),
                        "reference_price": reference_close,
                        "reference_time": (
                            first["timestamp"].isoformat()
                            if hasattr(first["timestamp"], "isoformat")
                            else str(first["timestamp"])
                        ),
                        "signal_time": (
                            current["timestamp"].isoformat()
                            if hasattr(current["timestamp"], "isoformat")
                            else str(current["timestamp"])
                        ),
                        "price": current["close"],
                        "volume": current["volume"],
                        "impulse_candles": [serialise(item) for item in impulse],
                        "consolidation_candles": [serialise(item) for item in pause_rows],
                        "breakout_candle": serialise(current),
                        "pattern": f"Combination {impulse_count}: {impulse_count} bullish candle(s), "
                                   f"{len(pause_rows)} consolidation candle(s), then close above reference",
                    }
                    previous = found.get(signal_index)
                    if previous is None or impulse_count > previous["impulse_count"]:
                        found[signal_index] = candidate
                    break

                # A pause must stay below/at the reference and have a smaller
                # real body than the first bullish candle. A sixth pause expires it.
                if (
                    len(pause_rows) < max_consolidation
                    and current["close"] <= reference_close
                    and current["body"] < reference_body
                ):
                    pause_rows.append(current)
                    continue
                break

    return [found[index] for index in sorted(found)]
