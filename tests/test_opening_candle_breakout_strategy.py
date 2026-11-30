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
    rows = [
        candle(9, 15, 100, 105, 98, 103),
        candle(9, 30, 103, 106, 102, 104),
    ]
    assert detect_opening_candle_high_breakout(rows, 15, trade_date=DAY) is None
    rows.append(candle(9, 45, 104, 107, 103, 105))
    signal = detect_opening_candle_high_breakout(
        rows, 15, now=datetime(2026, 11, 30, 10, 0, tzinfo=IST), trade_date=DAY
    )
    assert signal is not None
    assert signal["opening_high"] == 105
    assert signal["breakout_close"] == 105


def test_15m_wick_above_level_without_close_does_not_trigger():
    rows = [
        candle(9, 15, 100, 105, 98, 103),
        candle(9, 30, 103, 108, 102, 104),
    ]
    assert detect_opening_candle_high_breakout(rows, 15, trade_date=DAY) is None


def test_hourly_opening_bar_is_not_usable_before_1015():
    rows = [
        candle(9, 15, 100, 105, 98, 103),
        candle(10, 15, 104, 109, 103, 108),
    ]
    assert detect_opening_candle_high_breakout(
        rows, 60, now=datetime(2026, 11, 30, 10, 14, tzinfo=IST), trade_date=DAY
    ) is None
    signal = detect_opening_candle_high_breakout(
        rows, 60, now=datetime(2026, 11, 30, 11, 15, tzinfo=IST), trade_date=DAY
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
