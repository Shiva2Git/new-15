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
