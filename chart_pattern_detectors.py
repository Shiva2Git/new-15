"""Four rule-based bullish patterns transcribed from the four chart_img references.

A setup is identified on its own timeframe. Higher-timeframe setups are not alerts
until a completed 5-minute candle closes strictly above both setup reference closes.
"""
from __future__ import annotations

import pandas as pd


def _rows(frame):
    if frame is None or len(frame) < 3:
        return None
    data = frame.reset_index()
    if "Datetime" not in data.columns:
        first = data.columns[0]
        data = data.rename(columns={first: "Datetime"})
    required = {"Open", "High", "Low", "Close", "Volume", "Datetime"}
    if not required.issubset(data.columns):
        return None
    return data


def _candle(row):
    return {key: float(row[key]) for key in ("Open", "High", "Low", "Close", "Volume")}


def _bull(row):
    return float(row["Close"]) > float(row["Open"])


def _body(row):
    return abs(float(row["Close"]) - float(row["Open"]))


def _range(row):
    return max(float(row["High"]) - float(row["Low"]), 0.000001)


def _base_signal(rows, first_i, second_i, setup_i, name):
    first, second, setup = rows.iloc[first_i], rows.iloc[second_i], rows.iloc[setup_i]
    return {
        "pattern": name,
        "reference_candle_1_time": first["Datetime"],
        "reference_candle_2_time": second["Datetime"],
        "reference_high_1": float(first["High"]),
        "reference_high_2": float(second["High"]),
        "reference_close_1": float(first["Close"]),
        "reference_close_2": float(second["Close"]),
        "breakout_level": max(float(first["Close"]), float(second["Close"])),
        "setup_time": setup["Datetime"],
        "setup_index": setup_i,
        "reference_index_1": first_i,
        "reference_index_2": second_i,
        "stop_reference": min(float(first["Low"]), float(second["Low"])),
    }


def detect_pattern_1_impulse_pause(frame):
    """Large bullish impulse, one or two small pause candles, then continuation."""
    rows = _rows(frame)
    if rows is None:
        return []
    out = []
    for i in range(2, len(rows)):
        for pause_count in (1, 2):
            first_i = i - pause_count - 1
            if first_i < 0:
                continue
            impulse = rows.iloc[first_i]
            pauses = rows.iloc[first_i + 1:i]
            continuation = rows.iloc[i]
            impulse_ok = _body(impulse) >= _range(impulse) * 0.55 and _bull(impulse)
            pauses_ok = all(
                _body(pause) <= _body(impulse) * 0.55
                and float(pause["Low"]) >= float(impulse["Low"])
                and _range(pause) <= _body(impulse) * 0.85
                for _, pause in pauses.iterrows()
            )
            reference_close = max(float(impulse["Close"]), *(float(x["Close"]) for _, x in pauses.iterrows()))
            breakout_ok = _bull(continuation) and float(continuation["Close"]) > reference_close
            if impulse_ok and pauses_ok and breakout_ok:
                out.append(_base_signal(rows, first_i, i - 1, i,
                                        "P1 · Bullish impulse / 1–2 candle pause / continuation"))
                break
    return out


def detect_pattern_2_pullback_reclaim(frame):
    """Bullish impulse, controlled bearish pullback, bullish reclaim candle."""
    rows = _rows(frame)
    if rows is None:
        return []
    out = []
    for i in range(2, len(rows)):
        a, b, c = rows.iloc[i - 2], rows.iloc[i - 1], rows.iloc[i]
        impulse = _bull(a) and _body(a) >= _range(a) * 0.45
        pullback = not _bull(b) and float(b["Low"]) > float(a["Low"])
        reclaim = _bull(c) and float(c["Close"]) > max(float(a["Close"]), float(b["Close"]))
        if impulse and pullback and reclaim:
            out.append(_base_signal(rows, i - 2, i - 1, i, "P2 · Controlled pullback / bullish reclaim"))
    return out


def detect_pattern_3_high_tight_base(frame):
    """Strong bullish candle followed by two compact candles holding near its high."""
    rows = _rows(frame)
    if rows is None or len(rows) < 4:
        return []
    out = []
    for i in range(3, len(rows)):
        a, b, c, d = (rows.iloc[j] for j in (i - 3, i - 2, i - 1, i))
        impulse = _bull(a) and _body(a) >= _range(a) * 0.55
        compact = all(_range(x) <= _body(a) * 0.65 for x in (b, c))
        holds_high = min(float(b["Low"]), float(c["Low"])) >= (
            float(a["Low"]) + _range(a) * 0.55
        )
        breakout = _bull(d) and float(d["Close"]) > max(float(a["Close"]), float(b["Close"]))
        if impulse and compact and holds_high and breakout:
            out.append(_base_signal(rows, i - 3, i - 2, i, "P3 · High tight base breakout"))
    return out


def detect_pattern_4_bearish_dip_bullish_reversal(frame):
    """Bullish impulse, bearish dip, then bullish candle reclaiming both prior highs."""
    rows = _rows(frame)
    if rows is None:
        return []
    out = []
    for i in range(2, len(rows)):
        a, b, c = rows.iloc[i - 2], rows.iloc[i - 1], rows.iloc[i]
        impulse = _bull(a) and _body(a) >= _range(a) * 0.40
        dip = not _bull(b) and float(b["Low"]) > float(a["Low"])
        reversal = (
            _bull(c)
            and float(c["Open"]) <= float(b["Close"])
            and float(c["Close"]) > max(float(a["Close"]), float(b["Close"]))
        )
        if impulse and dip and reversal:
            out.append(_base_signal(rows, i - 2, i - 1, i, "P4 · Impulse / dip / bullish reversal"))
    return out


DETECTORS = (
    detect_pattern_1_impulse_pause,
    detect_pattern_2_pullback_reclaim,
    detect_pattern_3_high_tight_base,
    detect_pattern_4_bearish_dip_bullish_reversal,
)


def detect_chart_patterns(frame):
    """Return deduplicated pattern setups in chronological order."""
    found = []
    seen = set()
    for detector in DETECTORS:
        for signal in detector(frame):
            key = (signal["pattern"], signal["setup_time"])
            if key not in seen:
                seen.add(key)
                found.append(signal)
    return sorted(found, key=lambda item: (item["setup_time"], item["pattern"]))


def is_5m_close_confirmation(close, first_reference_close, second_reference_close):
    """A wick is insufficient; the completed 5m close must clear both reference closes."""
    return float(close) > max(float(first_reference_close), float(second_reference_close))
