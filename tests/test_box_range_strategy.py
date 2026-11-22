import unittest
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from box_range_strategy import detect_box_range_breakout, backtest_box_range_breakout

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 20)


def candle(minute, open_price, high, low, close):
    return {
        "timestamp": datetime.combine(DAY, time(9, 15), tzinfo=IST) + timedelta(minutes=minute),
        "open": open_price, "high": high, "low": low, "close": close, "volume": 1000,
    }


class BoxRangeStrategyTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            candle(0, 100, 102, 99, 101),
            candle(15, 101, 103, 100, 102),
            candle(30, 102, 103, 99.5, 100),
            candle(45, 100, 102.8, 100, 102),
            candle(60, 102, 103.2, 100.2, 101),
            candle(75, 101, 104.5, 101, 104),
            candle(90, 103.8, 104.4, 103.1, 104),
            candle(105, 104, 108, 105.5, 107),
        ]

    def test_breakout_and_bullish_retest(self):
        signal = detect_box_range_breakout(self.rows)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["box_high"], 103.2)
        self.assertEqual(signal["entry_price"], 104.0)
        self.assertLess(signal["stop_price"], signal["entry_price"])

    def test_no_buy_on_breakout_without_retest(self):
        self.assertIsNone(detect_box_range_breakout(self.rows[:6]))

    def test_retest_must_close_above_box_high(self):
        rows = self.rows[:7]
        rows[-1] = candle(90, 103.4, 103.8, 103.0, 103.1)
        self.assertIsNone(detect_box_range_breakout(rows))

    def test_backtest_uses_future_candles_only_for_exit(self):
        result = backtest_box_range_breakout(self.rows)
        self.assertIsNotNone(result)
        self.assertEqual(result["outcome"], "Target hit")
        self.assertGreater(result["realized_r"], 0)


if __name__ == "__main__":
    unittest.main()
