from gapup_5m_pattern import detect_gapup_two_candle_pattern


def candle(open_, high, low, close):
    return {"open": open_, "high": high, "low": low, "close": close, "volume": 1000}


def valid_pair():
    return [
        candle(110, 115, 110, 114.5),
        candle(114.5, 120, 114.5, 119.5),
    ]


def test_accepts_gapup_two_bullish_candles_without_lower_wicks():
    result = detect_gapup_two_candle_pattern(valid_pair(), 109)
    assert result is not None
    assert result["pattern_type"] == "TWO_BULLISH_NO_LOWER_WICK"
    assert result["gap_pct"] > 0


def test_rejects_first_candle_with_lower_wick():
    candles = valid_pair()
    candles[0]["low"] = 109.5
    assert detect_gapup_two_candle_pattern(candles, 109) is None


def test_rejects_second_candle_with_lower_wick():
    candles = valid_pair()
    candles[1]["low"] = 114.0
    assert detect_gapup_two_candle_pattern(candles, 109) is None


def test_rejects_non_gapup_open():
    assert detect_gapup_two_candle_pattern(valid_pair(), 110) is None


def test_rejects_non_bullish_first_or_second_candle():
    candles = valid_pair()
    candles[1]["close"] = candles[1]["open"]
    assert detect_gapup_two_candle_pattern(candles, 109) is None


def test_rejects_second_candle_that_does_not_close_above_first():
    candles = valid_pair()
    candles[1]["close"] = candles[0]["close"]
    assert detect_gapup_two_candle_pattern(candles, 109) is None
