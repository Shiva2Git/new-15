from __future__ import annotations

from typing import Any

import pandas as pd


DEFAULT_THRESHOLDS = {
    "impulse_min_body_to_range": 0.60,
    "impulse_max_each_wick_to_range": 0.20,
    "pause_max_body_to_range": 0.50,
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
    }


def detect_bullish_impulse_pause(
    candles: Any,
    *,
    impulse_min_body_to_range: float = DEFAULT_THRESHOLDS["impulse_min_body_to_range"],
    impulse_max_each_wick_to_range: float = DEFAULT_THRESHOLDS["impulse_max_each_wick_to_range"],
    pause_max_body_to_range: float = DEFAULT_THRESHOLDS["pause_max_body_to_range"],
    pause_max_each_wick_to_range: float = DEFAULT_THRESHOLDS["pause_max_each_wick_to_range"],
    pause_max_body_to_impulse: float = 0.60,
    pause_max_range_to_impulse: float = 0.80,
) -> dict[str, Any]:
    """
    Detect the user's three-candle bullish setup on the final three supplied candles.

    Candle 1: bullish impulse with a large body and short upper/lower wicks.
    Candles 2 and 3: each has a small body and short upper/lower wicks;
    either candle may be bullish or bearish.

    The caller must pass completed 15-minute candles only.
    """
    normalised = _normalise_candles(candles)
    if len(normalised) != 3:
        return {"matched": False, "rejection_code": "INVALID_CANDLES", "rejected_candle": None, "reason": "Exactly three valid candles are required."}

    metrics = [_measure(candle) for candle in normalised]
    impulse, pause_1, pause_2 = metrics

    if not impulse["bullish"]:
        return {"matched": False, "rejection_code": "C1_NOT_BULLISH", "rejected_candle": 1, "reason": "Candle 1 is not bullish.", "metrics": metrics}
    if impulse["body_ratio"] < float(impulse_min_body_to_range):
        return {"matched": False, "rejection_code": "C1_BODY_TOO_SMALL", "rejected_candle": 1, "reason": "Candle 1 body is not strong enough.", "metrics": metrics}
    if (
        impulse["upper_wick_ratio"] > float(impulse_max_each_wick_to_range)
        or impulse["lower_wick_ratio"] > float(impulse_max_each_wick_to_range)
    ):
        return {"matched": False, "rejection_code": "C1_WICK_TOO_LARGE", "rejected_candle": 1, "reason": "Candle 1 has a wick that is too large.", "metrics": metrics}

    for index, pause in enumerate((pause_1, pause_2), start=2):
        if pause["body"] > impulse["body"] * float(pause_max_body_to_impulse):
            return {"matched": False, "rejection_code": f"C{index}_BODY_TOO_LARGE_RELATIVE", "rejected_candle": index, "reason": f"Candle {index} body is too large relative to Candle 1.", "metrics": metrics}
        if pause["range"] > impulse["range"] * float(pause_max_range_to_impulse):
            return {"matched": False, "rejection_code": f"C{index}_RANGE_TOO_LARGE", "rejected_candle": index, "reason": f"Candle {index} range is too large relative to Candle 1.", "metrics": metrics}
        if pause["body"] == 0:
            return {"matched": False, "rejection_code": f"C{index}_NEUTRAL", "rejected_candle": index, "reason": f"Candle {index} is neutral/doji, not bullish or bearish.", "metrics": metrics}
        if pause["body_ratio"] > float(pause_max_body_to_range):
            return {
                "matched": False,
                "rejection_code": f"C{index}_BODY_TOO_LARGE",
                "rejected_candle": index,
                "reason": f"Candle {index} body is too large.",
                "metrics": metrics,
            }
        if (
            pause["upper_wick_ratio"] > float(pause_max_each_wick_to_range)
            or pause["lower_wick_ratio"] > float(pause_max_each_wick_to_range)
        ):
            return {
                "matched": False,
                "rejection_code": f"C{index}_WICK_TOO_LARGE",
                "rejected_candle": index,
                "reason": f"Candle {index} has a wick that is too large.",
                "metrics": metrics,
            }

    return {
        "matched": True,
        "rejection_code": None,
        "rejected_candle": None,
        "reason": "Bullish impulse followed by two small-body, small-wick candles.",
        "metrics": metrics,
        "candle_directions": [
            "bullish",
            "bullish" if pause_1["bullish"] else "bearish" if normalised[1]["close"] < normalised[1]["open"] else "neutral",
            "bullish" if pause_2["bullish"] else "bearish" if normalised[2]["close"] < normalised[2]["open"] else "neutral",
        ],
    }
