from __future__ import annotations

from typing import Any

import pandas as pd


DEFAULT_THRESHOLDS = {
    "impulse_min_body_to_range": 0.60,
    "impulse_max_each_wick_to_range": 0.20,
    "pause_max_body_to_range": 0.40,
    "pause_max_each_wick_to_range": 0.30,
}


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
    upper_wick = high - max(open_price, close)
    lower_wick = min(open_price, close) - low
    return {
        "range": candle_range,
        "body": body,
        "upper_wick": upper_wick,
        "lower_wick": lower_wick,
        "body_ratio": body / candle_range,
        "upper_wick_ratio": upper_wick / candle_range,
        "lower_wick_ratio": lower_wick / candle_range,
        "bullish": close > open_price,
        "bearish": close < open_price,
    }


def detect_bullish_impulse_pause(
    candles: Any,
    *,
    impulse_min_body_to_range: float = DEFAULT_THRESHOLDS["impulse_min_body_to_range"],
    impulse_max_each_wick_to_range: float = DEFAULT_THRESHOLDS["impulse_max_each_wick_to_range"],
    pause_max_body_to_range: float = DEFAULT_THRESHOLDS["pause_max_body_to_range"],
    pause_max_each_wick_to_range: float = DEFAULT_THRESHOLDS["pause_max_each_wick_to_range"],
) -> dict[str, Any]:
    """
    Detect the requested three-candle bullish impulse and retracement pattern.

    Candle 1: bullish gain candle; body >= 60% of range; each wick <= 20%.
    Candles 2 and 3: either colour, each body <= 40% and each wick <= 30%.
    Neither pause candle may trade below Candle 1's 0.5 Fibonacci retracement,
    calculated as (Candle 1 high + Candle 1 low) / 2.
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
    impulse, pause_1, pause_2 = metrics
    impulse_candle = normalised[0]
    fib_0_5 = (impulse_candle["high"] + impulse_candle["low"]) / 2.0

    if not impulse["bullish"]:
        return {"matched": False, "rejection_code": "C1_NOT_BULLISH", "rejected_candle": 1, "reason": "Candle 1 is not bullish.", "metrics": metrics, "fib_0_5": fib_0_5}
    if impulse["body_ratio"] < float(impulse_min_body_to_range):
        return {"matched": False, "rejection_code": "C1_BODY_TOO_SMALL", "rejected_candle": 1, "reason": "Candle 1 body is below the required 60% of its range.", "metrics": metrics, "fib_0_5": fib_0_5}
    if (
        impulse["upper_wick_ratio"] > float(impulse_max_each_wick_to_range)
        or impulse["lower_wick_ratio"] > float(impulse_max_each_wick_to_range)
    ):
        return {"matched": False, "rejection_code": "C1_WICK_TOO_LARGE", "rejected_candle": 1, "reason": "Candle 1 upper or lower wick exceeds 20% of its range.", "metrics": metrics, "fib_0_5": fib_0_5}

    effective_pause_body_limit = min(float(pause_max_body_to_range), 0.40)
    for index, (pause, candle) in enumerate(zip((pause_1, pause_2), normalised[1:]), start=2):
        if candle["low"] < fib_0_5:
            return {
                "matched": False,
                "rejection_code": f"C{index}_BROKE_FIB_0_5",
                "rejected_candle": index,
                "reason": f"Candle {index} traded below Candle 1's 0.5 Fibonacci level ({fib_0_5:.4f}).",
                "metrics": metrics,
                "fib_0_5": fib_0_5,
            }
        if pause["body_ratio"] > effective_pause_body_limit:
            return {
                "matched": False,
                "rejection_code": f"C{index}_BODY_TOO_LARGE",
                "rejected_candle": index,
                "reason": f"Candle {index} body exceeds 40% of its range.",
                "metrics": metrics,
                "fib_0_5": fib_0_5,
            }
        if (
            pause["upper_wick_ratio"] > float(pause_max_each_wick_to_range)
            or pause["lower_wick_ratio"] > float(pause_max_each_wick_to_range)
        ):
            return {
                "matched": False,
                "rejection_code": f"C{index}_WICK_TOO_LARGE",
                "rejected_candle": index,
                "reason": f"Candle {index} upper or lower wick exceeds 30% of its range.",
                "metrics": metrics,
                "fib_0_5": fib_0_5,
            }

    directions = [
        "bullish",
        "bullish" if pause_1["bullish"] else "bearish" if pause_1["bearish"] else "neutral",
        "bullish" if pause_2["bullish"] else "bearish" if pause_2["bearish"] else "neutral",
    ]
    return {
        "matched": True,
        "rejection_code": None,
        "rejected_candle": None,
        "reason": "Bullish impulse followed by two controlled pause candles holding above its 0.5 Fibonacci level.",
        "metrics": metrics,
        "fib_0_5": fib_0_5,
        "candle_directions": directions,
    }
