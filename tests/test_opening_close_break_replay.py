from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

from opening_close_break_replay import simulate_opening_close_break

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 30)


def candle(h, m, duration, close, high=None):
    stamp = datetime.combine(DAY, time(h, m), tzinfo=IST)
    return {
        "timestamp": stamp,
        "open": close - 1,
        "high": high if high is not None else close + 1,
        "low": close - 2,
        "close": close,
        "volume": 10000,
    }


def base_data(second_close=100, third_close=100, five_minute=None):
    fifteen = [
        candle(9, 15, 15, 100),
        candle(9, 30, 15, second_close),
        candle(9, 45, 15, third_close),
    ]
    five = five_minute or [candle(9, 30, 5, 99, high=105)]
    return five, fifteen


def test_wick_above_reference_does_not_trigger_buy():
    five, fifteen = base_data(five_minute=[candle(9, 30, 5, 99, high=105)])
    result = simulate_opening_close_break("ABC", "ABC Ltd", five, fifteen,
        datetime.combine(DAY, time(9, 40), tzinfo=IST))
    assert result["buy_candle_time"] is None


def test_completed_5m_close_above_first_15m_close_triggers():
    five, fifteen = base_data(five_minute=[
        candle(9, 30, 5, 99),
        candle(9, 35, 5, 100.01),
    ])
    result = simulate_opening_close_break("ABC", "ABC Ltd", five, fifteen,
        datetime.combine(DAY, time(9, 40), tzinfo=IST))
    assert result["buy_candle_time"] == datetime.combine(DAY, time(9, 35), tzinfo=IST)
    assert result["buy_candle_close"] == 100.01


def test_second_or_third_15m_close_above_reference_retains_stock():
    five, fifteen = base_data(second_close=99, third_close=101)
    result = simulate_opening_close_break("ABC", "ABC Ltd", five, fifteen,
        datetime.combine(DAY, time(10, 0), tzinfo=IST))
    assert result["filter_status"] == "RETAINED"


def test_both_second_and_third_15m_closes_not_above_removes_stock():
    five, fifteen = base_data(second_close=99, third_close=100)
    result = simulate_opening_close_break("ABC", "ABC Ltd", five, fifteen,
        datetime.combine(DAY, time(10, 0), tzinfo=IST))
    assert result["filter_status"] == "REMOVED"


def test_no_removal_before_third_15m_candle_is_complete():
    five, fifteen = base_data(second_close=99, third_close=99)
    result = simulate_opening_close_break("ABC", "ABC Ltd", five, fifteen,
        datetime.combine(DAY, time(9, 55), tzinfo=IST))
    assert result["filter_status"] == "PENDING"
