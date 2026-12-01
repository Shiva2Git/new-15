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



def five_minute_session(until_hour, until_minute, close_by_start):
    rows = []
    stamp = datetime.combine(DAY, time(9, 15), tzinfo=IST)
    end = datetime.combine(DAY, time(until_hour, until_minute), tzinfo=IST)
    while stamp + timedelta(minutes=5) <= end:
        close = float(close_by_start.get(stamp.strftime("%H:%M"), 100))
        rows.append({
            "timestamp": stamp,
            "open": close - 0.5,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1000,
        })
        stamp += timedelta(minutes=5)
    return rows


def test_dynamic_5m_reference_uses_second_and_third_5m_closes():
    five = five_minute_session(9, 30, {"09:15": 100, "09:20": 101, "09:25": 99})
    result = simulate_opening_close_break(
        "ABC", "ABC Ltd", five, simulated_now=datetime.combine(DAY, time(9, 30), tzinfo=IST),
        reference_timeframe_minutes=5,
    )
    assert result["first_reference_close"] == 100
    assert result["second_reference_close"] == 101
    assert result["filter_status"] == "RETAINED"
    assert result["reference_timeframe"] == "5m"


def test_dynamic_1h_reference_waits_for_three_complete_hourly_bars():
    five = five_minute_session(
        12, 15,
        {"09:15": 100, "10:15": 99, "11:15": 101},
    )
    pending = simulate_opening_close_break(
        "ABC", "ABC Ltd", five, simulated_now=datetime.combine(DAY, time(11, 15), tzinfo=IST),
        reference_timeframe_minutes=60,
    )
    completed = simulate_opening_close_break(
        "ABC", "ABC Ltd", five, simulated_now=datetime.combine(DAY, time(12, 15), tzinfo=IST),
        reference_timeframe_minutes=60,
    )
    assert pending["filter_status"] == "PENDING"
    assert completed["first_reference_close"] == 100
    assert completed["second_reference_close"] == 99
    assert completed["third_reference_close"] == 101
    assert completed["filter_status"] == "RETAINED"
