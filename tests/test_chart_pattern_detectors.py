import pandas as pd

from chart_pattern_detectors import (
    detect_pattern_1_impulse_pause,
    detect_pattern_2_pullback_reclaim,
    detect_pattern_3_high_tight_base,
    detect_pattern_4_bearish_dip_bullish_reversal,
    is_5m_close_confirmation,
)


def frame(rows):
    return pd.DataFrame(
        rows,
        columns=["Open", "High", "Low", "Close", "Volume"],
        index=pd.date_range("2026-12-01 09:15", periods=len(rows), freq="5min", tz="Asia/Kolkata"),
    ).rename_axis("Datetime")


def test_pattern_1_impulse_pause():
    data = frame([(100,112,99,110,20000),(108,111,107,109,12000),(110,114,109,113,21000)])
    assert len(detect_pattern_1_impulse_pause(data)) == 1


def test_pattern_2_pullback_reclaim():
    data = frame([(100,112,99,110,20000),(109,110,104,106,12000),(106,114,105,113,21000)])
    assert len(detect_pattern_2_pullback_reclaim(data)) == 1


def test_pattern_3_high_tight_base():
    data = frame([(100,112,99,110,20000),(109,111,108,110,12000),(110,112,109,111,12000),(111,115,110,114,21000)])
    assert len(detect_pattern_3_high_tight_base(data)) == 1


def test_pattern_4_bearish_dip_reversal():
    data = frame([(100,112,99,110,20000),(109,110,104,106,12000),(105,115,104,114,21000)])
    assert len(detect_pattern_4_bearish_dip_bullish_reversal(data)) == 1


def test_5m_close_must_clear_both_reference_closes():
    assert is_5m_close_confirmation(110.01, 109, 110)
    assert not is_5m_close_confirmation(110, 109, 110)
    assert not is_5m_close_confirmation(109.99, 109, 110)


def test_pattern_breakout_uses_reference_closes_not_wick_highs():
    data = frame([
        (100, 120, 99, 110, 20000),
        (108, 119, 107, 109, 12000),
        (109, 115, 108, 110.5, 21000),
    ])
    signals = detect_pattern_1_impulse_pause(data)
    assert len(signals) == 1
    assert signals[0]["reference_close_1"] == 110
    assert signals[0]["reference_close_2"] == 109
    assert signals[0]["breakout_level"] == 110


def test_pattern_1_accepts_two_pause_candles_like_reference_chart():
    data = frame([
        (100,112,99,110,20000),
        (109,111,108,110,12000),
        (109,110,108,109,11000),
        (110,114,109,113,21000),
    ])
    assert len(detect_pattern_1_impulse_pause(data)) == 1
