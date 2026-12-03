import pandas as pd

from bullish_pattern_scanner import detect_three_candle_pattern, detect_three_candle_patterns


def frame(rows):
    return pd.DataFrame(
        rows,
        columns=["Open", "High", "Low", "Close", "Volume"],
        index=pd.date_range("2026-12-01 09:15", periods=len(rows), freq="5min", tz="Asia/Kolkata"),
    ).rename_axis("Datetime")


def valid_reference_shape():
    return [
        (100.0, 111.0, 99.0, 110.0, 50000),
        (109.5, 110.0, 108.7, 109.0, 18000),
        (109.1, 109.55, 108.65, 109.1, 22001),
    ]


def test_accepts_red_pause_and_doji_third_candle():
    result = detect_three_candle_pattern(frame(valid_reference_shape()))
    assert result is not None
    assert result["second_candle"]["close"] < result["second_candle"]["open"]
    assert result["third_candle"]["close"] == result["third_candle"]["open"]


def test_rejects_oversized_pause_wick():
    rows = valid_reference_shape()
    rows[1] = (109.5, 112.0, 108.7, 109.0, 18000)
    assert detect_three_candle_pattern(frame(rows)) is None


def test_rejects_deep_pullback_below_upper_half():
    rows = valid_reference_shape()
    rows[1] = (109.5, 110.0, 104.5, 109.0, 18000)
    assert detect_three_candle_pattern(frame(rows)) is None


def test_rejects_pause_candle_that_is_too_wide():
    rows = valid_reference_shape()
    rows[2] = (109.1, 112.0, 107.0, 109.1, 22001)
    assert detect_three_candle_pattern(frame(rows)) is None


def test_scans_all_consecutive_three_candle_windows():
    first = valid_reference_shape()
    rows = first + [
        (109.2, 109.7, 108.8, 109.3, 21000),
        (109.3, 109.8, 108.9, 109.2, 22000),
        (109.2, 109.6, 108.8, 109.1, 23000),
    ]
    matches = detect_three_candle_patterns(frame(rows))
    assert len(matches) >= 1
