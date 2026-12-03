from gapup_5m_pattern import detect_gapup_three_candle_pattern


def candle(open_, high, low, close):
    return {"open": open_, "high": high, "low": low, "close": close, "volume": 1000}


def base_candles(third):
    return [
        candle(110, 114, 109, 113),
        candle(113, 118, 112, 117),
        third,
    ]


def test_accepts_gapup_and_two_bullish_impulse_candles_with_low_sweep():
    result = detect_gapup_three_candle_pattern(
        base_candles(candle(117, 119, 111, 118.5)), 109
    )
    assert result is not None
    assert result["pattern_type"] == "LOW_SWEEP_REJECTION"
    assert result["swept_second_low"] is True


def test_accepts_lower_wick_rejection_without_sweeping_second_low():
    result = detect_gapup_three_candle_pattern(
        base_candles(candle(117, 119, 115, 118.5)), 109
    )
    assert result is not None
    assert result["pattern_type"] == "LOWER_WICK_REJECTION"
    assert result["swept_second_low"] is False


def test_rejects_non_gapup_open():
    assert detect_gapup_three_candle_pattern(
        base_candles(candle(117, 119, 115, 118.5)), 110
    ) is None


def test_rejects_non_bullish_first_two_candles():
    candles = base_candles(candle(117, 119, 115, 118.5))
    candles[1] = candle(113, 118, 112, 112.5)
    assert detect_gapup_three_candle_pattern(candles, 109) is None


def test_rejects_third_candle_without_long_lower_wick_or_close_near_high():
    assert detect_gapup_three_candle_pattern(
        base_candles(candle(117, 119, 116, 117.5)), 109
    ) is None
