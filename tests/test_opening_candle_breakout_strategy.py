from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from opening_candle_breakout_strategy import (
    aggregate_to_timeframe,
    detect_opening_candle_high_breakout,
)

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 30)


def candle(hour, minute, open_price, high, low, close):
    return {
        "timestamp": datetime(DAY.year, DAY.month, DAY.day, hour, minute, tzinfo=IST),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1000,
    }


def test_15m_requires_completed_close_above_opening_close():
    opening_rows = [candle(9, 15, 100, 105, 98, 103)]
    confirmation_rows = [
        candle(9, 30, 103, 106, 102, 103.5),
        candle(9, 35, 103.5, 107, 103, 104),
    ]
    assert detect_opening_candle_high_breakout(
        opening_rows, 15, trade_date=DAY, confirmation_candles=confirmation_rows
    ) is None
    signal = detect_opening_candle_high_breakout(
        opening_rows, 15, now=datetime(2026, 11, 30, 9, 40, tzinfo=IST),
        trade_date=DAY, confirmation_candles=confirmation_rows
    )
    assert signal is not None
    assert signal["opening_high"] == 105
    assert signal["opening_close"] == 103
    assert signal["breakout_level"] == 103
    assert signal["breakout_level_type"] == "close"
    assert signal["breakout_close"] == 104
    assert signal["confirmation_timeframe"] == "5m"


def test_15m_wick_above_close_level_without_close_does_not_trigger():
    opening_rows = [candle(9, 15, 100, 105, 98, 103)]
    wick_only = [candle(9, 30, 102, 108, 101, 102.5)]
    red_close = [candle(9, 30, 104, 107, 103, 102)]
    assert detect_opening_candle_high_breakout(
        opening_rows, 15, trade_date=DAY, confirmation_candles=wick_only
    ) is None
    assert detect_opening_candle_high_breakout(
        opening_rows, 15, trade_date=DAY, confirmation_candles=red_close
    ) is None


def test_hourly_opening_bar_is_not_usable_before_1015():
    opening_rows = [candle(9, 15, 100, 105, 98, 103)]
    confirmation_rows = [candle(10, 15, 106, 109, 105, 108)]
    assert detect_opening_candle_high_breakout(
        opening_rows, 60, now=datetime(2026, 11, 30, 10, 19, tzinfo=IST),
        trade_date=DAY, confirmation_candles=confirmation_rows
    ) is None
    signal = detect_opening_candle_high_breakout(
        opening_rows, 60, now=datetime(2026, 11, 30, 10, 20, tzinfo=IST),
        trade_date=DAY, confirmation_candles=confirmation_rows
    )
    assert signal is not None
    assert signal["timeframe"] == "1h"


def test_four_15m_candles_form_one_hour_bar():
    rows = [
        candle(9, 15, 100, 102, 99, 101),
        candle(9, 30, 101, 104, 100, 103),
        candle(9, 45, 103, 105, 102, 104),
        candle(10, 0, 104, 106, 103, 105),
    ]
    hourly = aggregate_to_timeframe(rows, 60)
    assert len(hourly) == 1
    assert hourly[0]["timestamp"] == datetime(2026, 11, 30, 9, 15, tzinfo=IST)
    assert hourly[0]["high"] == 106
    assert hourly[0]["low"] == 99
    assert hourly[0]["close"] == 105


def test_15m_close_level_triggers_even_when_5m_close_is_below_opening_high():
    opening_rows = [candle(9, 15, 100, 110, 98, 103)]
    confirmation_rows = [candle(9, 30, 102, 105, 101, 104)]
    signal = detect_opening_candle_high_breakout(
        opening_rows, 15, now=datetime(2026, 11, 30, 9, 35, tzinfo=IST),
        trade_date=DAY, confirmation_candles=confirmation_rows
    )
    assert signal is not None
    assert signal["breakout_level"] == 103
    assert signal["breakout_close"] == 104
    assert signal["breakout_close"] < signal["opening_high"]


def test_1h_rule_remains_opening_high_based():
    opening_rows = [candle(9, 15, 100, 110, 98, 103)]
    confirmation_rows = [candle(10, 15, 104, 112, 104, 111)]
    signal = detect_opening_candle_high_breakout(
        opening_rows, 60, now=datetime(2026, 11, 30, 10, 20, tzinfo=IST),
        trade_date=DAY, confirmation_candles=confirmation_rows
    )
    assert signal is not None
    assert signal["breakout_level"] == 110
    assert signal["breakout_level_type"] == "high"
