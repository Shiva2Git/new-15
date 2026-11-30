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


def test_15m_requires_completed_close_above_opening_high():
    opening_rows = [candle(9, 15, 100, 105, 98, 103)]
    confirmation_rows = [
        candle(9, 30, 104, 106, 103, 104.5),
        candle(9, 35, 104.5, 107, 104, 106),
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
    assert signal["breakout_close"] == 106
    assert signal["confirmation_timeframe"] == "5m"


def test_15m_wick_above_level_without_close_does_not_trigger():
    opening_rows = [candle(9, 15, 100, 105, 98, 103)]
    wick_only = [candle(9, 30, 104, 108, 102, 104)]
    red_close = [candle(9, 30, 106, 107, 104, 105)]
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
