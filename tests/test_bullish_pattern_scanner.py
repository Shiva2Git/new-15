import pandas as pd

from bullish_pattern_scanner import (
    detect_bullish_manipulation_patterns,
    detect_three_candle_pattern,
    detect_three_candle_patterns,
)


def frame(rows):
    return pd.DataFrame(
        rows, columns=["Open", "High", "Low", "Close", "Volume"],
        index=pd.date_range("2026-12-01 09:15", periods=len(rows), freq="5min", tz="Asia/Kolkata"),
    ).rename_axis("Datetime")


def valid_rows():
    return [
        (100.0, 111.0, 99.0, 110.0, 50000),
        (109.5, 110.0, 108.7, 109.0, 18000),
        (109.1, 109.55, 108.65, 109.1, 22001),
    ]


def test_matches_two_candle_manipulation_with_mixed_colours():
    result = detect_three_candle_pattern(frame(valid_rows()))
    assert result is not None
    assert result["manipulation_count"] == 2
    assert result["second_candle"]["close"] < result["second_candle"]["open"]


def test_accepts_more_than_two_manipulation_candles():
    rows = valid_rows() + [
        (109.1, 109.6, 108.8, 109.3, 24000),
        (109.3, 109.7, 108.9, 109.2, 25000),
    ]
    matches = detect_bullish_manipulation_patterns(frame(rows))
    assert len(matches) == 1
    assert matches[0]["manipulation_count"] == 4


def test_accepts_wick_probe_when_close_recovers():
    rows = valid_rows()
    rows[1] = (109.5, 110.0, 107.5, 109.0, 18000)
    assert detect_three_candle_pattern(frame(rows)) is not None


def test_rejects_manipulation_close_that_loses_buyer_control():
    rows = valid_rows()
    rows[1] = (109.5, 110.0, 99.0, 101.0, 18000)
    assert detect_three_candle_pattern(frame(rows)) is None


def test_rejects_pause_bar_that_expands_like_another_impulse():
    rows = valid_rows()
    rows[2] = (109.1, 115.0, 108.5, 114.5, 22001)
    assert detect_three_candle_pattern(frame(rows)) is None


def test_legacy_list_api_returns_variable_length_matches():
    rows = valid_rows() + [(109.2, 109.7, 108.8, 109.3, 23000)]
    matches = detect_three_candle_patterns(frame(rows))
    assert matches and matches[0]["manipulation_count"] == 3
