import unittest
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from opening_range_strategy import (
    backtest_opening_range_buy,
    build_opening_range_setup,
    detect_live_opening_range_buy,
    detect_opening_range_buy,
    is_opening_gain_eligible,
    opening_candle_gain_pct,
    eligibility_candle_from_15m,
)

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 20)


def candle(hour, minute, open_price, high, low, close):
    return {
        "timestamp": datetime.combine(DAY, time(hour, minute), tzinfo=IST),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1000,
    }


class OpeningRangeStrategyTests(unittest.TestCase):
    def setUp(self):
        self.first = candle(9, 15, 100, 105, 99, 104)
        self.eligibility = self.first
        self.second = candle(9, 30, 104, 105.5, 101, 103)
        self.third = candle(9, 45, 103, 106, 102, 105.5)

    def test_valid_opening_range_breakout(self):
        signal = detect_opening_range_buy([self.first, self.second, self.third], [self.eligibility])
        self.assertIsNotNone(signal)
        self.assertEqual(signal["range_high"], 105.5)
        self.assertEqual(signal["range_low"], 101)
        self.assertEqual(signal["sell_side_wick"], 2)
        self.assertEqual(signal["buy_side_wick"], 1.5)
        self.assertEqual(signal["second_body_size"], 1)
        self.assertEqual(signal["entry_level"], 105.5)

    def test_0915_fifteen_minute_gain_must_be_between_3_and_9_percent(self):
        self.assertAlmostEqual(opening_candle_gain_pct(self.eligibility), 4.0)
        self.assertTrue(is_opening_gain_eligible(self.eligibility))
        self.assertFalse(is_opening_gain_eligible(candle(9, 15, 100, 103, 99, 102.99)))
        self.assertTrue(is_opening_gain_eligible(candle(9, 15, 100, 110, 99, 103)))
        self.assertTrue(is_opening_gain_eligible(candle(9, 15, 100, 110, 99, 109)))
        self.assertFalse(is_opening_gain_eligible(candle(9, 15, 100, 111, 99, 109.01)))

    def test_eligibility_uses_0915_fifteen_minute_candle_not_0925(self):
        rows = [
            candle(9, 15, 100, 110, 99, 104),
            candle(9, 25, 100, 120, 99, 115),
        ]
        selected = eligibility_candle_from_15m(rows, DAY)
        self.assertEqual(selected["timestamp"].time(), time(9, 15))
        self.assertAlmostEqual(opening_candle_gain_pct(selected), 4.0)
        self.assertIsNone(opening_candle_gain_pct(rows[1]))

    def test_eligibility_candle_must_meet_gain_filter(self):
        invalid_eligibility = candle(9, 15, 100, 105, 99, 102.99)
        self.assertIsNone(build_opening_range_setup(self.first, self.second, invalid_eligibility))

    def test_second_close_must_be_inside_first_range(self):
        second = candle(9, 30, 106, 107, 101, 106)
        self.assertIsNone(build_opening_range_setup(self.first, second, self.eligibility))

    def test_second_candle_requires_both_wicks_and_small_bearish_body(self):
        no_upper_wick = candle(9, 30, 104, 104, 101, 103)
        no_lower_wick = candle(9, 30, 104, 105.5, 104, 103)
        bullish = candle(9, 30, 103, 105.5, 101, 104)
        large_body = candle(9, 30, 105, 106, 101, 102)
        self.assertIsNone(build_opening_range_setup(self.first, no_upper_wick, self.eligibility))
        self.assertIsNone(build_opening_range_setup(self.first, no_lower_wick, self.eligibility))
        self.assertIsNone(build_opening_range_setup(self.first, bullish, self.eligibility))
        self.assertIsNone(build_opening_range_setup(self.first, large_body, self.eligibility))

    def test_equal_high_is_not_a_breakout(self):
        third = candle(9, 45, 103, 104.5, 102, 104)
        self.assertIsNone(detect_opening_range_buy([self.first, self.second, third], [self.eligibility]))

    def test_live_trigger_uses_completed_five_minute_bars(self):
        rows = [
            candle(9, 15, 100, 102, 99.5, 101),
            candle(9, 20, 101, 104, 100.5, 103),
            candle(9, 25, 100, 105, 99, 104),
            candle(9, 30, 104, 104.5, 103, 104),
            candle(9, 35, 104, 104.2, 101, 102.5),
            candle(9, 40, 102.5, 104, 102, 103.8),
            candle(9, 45, 103, 105, 102.5, 104.8),
            candle(9, 50, 104.8, 105.2, 104, 105),
            candle(9, 55, 105, 106, 104.8, 105.5),
        ]
        before_first_close = datetime.combine(DAY, time(9, 49), tzinfo=IST)
        self.assertIsNone(detect_live_opening_range_buy(rows, before_first_close))

        after_first_close = datetime.combine(DAY, time(9, 50), tzinfo=IST)
        signal = detect_live_opening_range_buy(rows, after_first_close)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["breakout_5m_time"].time(), time(9, 45))
        self.assertGreater(signal["breakout_5m_high"], signal["range_high"])

    def test_backtest_target_hit(self):
        rows = [
            self.first,
            self.second,
            self.third,
            candle(10, 0, 105.5, 115, 105, 114.5),
        ]
        result = backtest_opening_range_buy(rows, 2.0, [self.eligibility])
        self.assertIsNotNone(result)
        self.assertEqual(result["outcome"], "Target hit")
        self.assertAlmostEqual(result["entry_price"], 105.5)
        self.assertAlmostEqual(result["stop_price"], 101)
        self.assertAlmostEqual(result["target_price"], 114.5)
        self.assertTrue(result["target_hit"])

    def test_backtest_same_candle_stop_target_is_conservative(self):
        third = candle(9, 45, 103, 115, 100, 105.5)
        result = backtest_opening_range_buy([self.first, self.second, third], 2.0, [self.eligibility])
        self.assertEqual(result["outcome"], "Stop first (same-candle ambiguity)")
        self.assertTrue(result["stop_hit"])
        self.assertFalse(result["target_hit"])

    def test_invalid_target_multiple_rejected(self):
        with self.assertRaises(ValueError):
            backtest_opening_range_buy([self.first, self.second, self.third], 0)


if __name__ == "__main__":
    unittest.main()
