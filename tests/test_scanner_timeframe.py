from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from scanner import opening_timeframe_close_break_confirms

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 30)


def frame_for_timeframe(minutes, closes):
    start = datetime.combine(DAY, time(9, 15), tzinfo=IST)
    index = [start + timedelta(minutes=minutes * offset) for offset in range(len(closes))]
    return pd.DataFrame({"Close": closes}, index=pd.DatetimeIndex(index))


def test_5m_scan_confirmation_uses_second_or_third_5m_close():
    frame = frame_for_timeframe(5, [100, 99, 100.1])
    assert opening_timeframe_close_break_confirms(frame, "ABC.NS", DAY, 5)


def test_15m_scan_confirmation_keeps_original_rule():
    frame = frame_for_timeframe(15, [100, 100.2, 99])
    assert opening_timeframe_close_break_confirms(frame, "ABC.NS", DAY, 15)


def test_1h_scan_confirmation_uses_second_or_third_hourly_close():
    frame = frame_for_timeframe(60, [100, 99, 101])
    assert opening_timeframe_close_break_confirms(frame, "ABC.NS", DAY, 60)


def test_wick_or_intrabar_high_is_not_used_for_confirmation():
    frame = pd.DataFrame(
        {"Close": [100, 99, 100]},
        index=pd.DatetimeIndex([
            datetime.combine(DAY, time(9, 15), tzinfo=IST),
            datetime.combine(DAY, time(9, 30), tzinfo=IST),
            datetime.combine(DAY, time(9, 45), tzinfo=IST),
        ]),
    )
    assert not opening_timeframe_close_break_confirms(frame, "ABC.NS", DAY, 15)
