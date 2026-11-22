import unittest
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from bullish_reversal_strategy import (
    backtest_bullish_reversal_breakout,
    detect_bullish_reversal_breakout,
)

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 20)


def candle(offset, open_price, high, low, close):
    return {
        "timestamp": datetime.combine(DAY, time(9, 15), tzinfo=IST) + timedelta(minutes=15 * offset),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1000,
    }


class BullishReversalStrategyTests(unittest.TestCase):
    def setUp(self):
        self.eligibility = {
            "timestamp": datetime.combine(DAY, time(9, 15), tzinfo=IST),
            "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000,
        }
        self.rows = [
            candle(0, 100, 105, 99, 104),
            candle(1, 104, 104.5, 101, 102),
            candle(2, 102, 104, 100, 103),
        ]

    def test_third_candle_must_close_bullish_above_first_high(self):
        rows = self.rows[:2] + [candle(2, 103, 106, 102, 105.5)]
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["confirmation_candle_number"], 3)
        self.assertEqual(signal["reference_high"], 105)
        self.assertEqual(signal["confirmation_candle_close"], 105.5)

    def test_wick_above_first_high_without_close_does_not_trigger(self):
        rows = self.rows[:2] + [candle(2, 103, 106, 102, 104.8)]
        invalid = dict(self.eligibility, close=102.99)
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=invalid))

    def test_later_candle_can_confirm_delayed_breakout(self):
        rows = self.rows + [
            candle(3, 103, 105, 102, 104),
            candle(4, 104, 105.2, 103, 104.5),
            candle(5, 104.5, 107, 104, 106),
        ]
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertEqual(signal["confirmation_candle_number"], 6)
        self.assertEqual(signal["bars_waited_after_third"], 3)

    def test_first_candle_gain_filter_applies(self):
        rows = [
            candle(0, 100, 103, 99, 103.4),
            *self.rows[1:2],
            candle(2, 103, 106, 102, 105.5),
        ]
        self.assertIsNone(detect_bullish_reversal_breakout(rows))

    def test_red_candle_close_above_high_is_not_bullish_confirmation(self):
        rows = self.rows[:2] + [candle(2, 106, 107, 105, 105.5)]
        self.assertIsNone(detect_bullish_reversal_breakout(rows))

    def test_first_valid_confirmation_only(self):
        rows = self.rows[:2] + [
            candle(2, 103, 106, 102, 105.5),
            candle(3, 105.5, 110, 105, 109),
        ]
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["confirmation_candle_number"], 3)

    def test_backtest_uses_first_confirmation_and_conservative_exit(self):
        rows = self.rows[:2] + [
            candle(2, 103, 106, 102, 105.5),
            candle(3, 105.5, 110, 105, 109),
        ]
        result = backtest_bullish_reversal_breakout(rows, 2.0, eligibility_candle=self.eligibility)
        self.assertIsNotNone(result)
        self.assertEqual(result["confirmation_candle_number"], 3)
        self.assertEqual(result["entry_price"], 105.5)
        self.assertEqual(result["stop_price"], 99)
        self.assertEqual(result["target_price"], 118.5)
        self.assertEqual(result["outcome"], "End of session")

    def test_quality_score_is_informational_and_does_not_block_core_breakout(self):
        rows = self.rows[:2] + [candle(2, 103, 106, 102, 105.5)]
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertIn(signal["quality_label"], {"STRONG", "DEVELOPING", "EARLY"})
        self.assertGreaterEqual(signal["quality_score"], 0)
        self.assertLessEqual(signal["quality_score"], signal["quality_max_score"])
        self.assertIn("higher_low", signal["quality_factors"])
        self.assertIn("volume_expansion", signal["quality_factors"])
        self.assertIn("bearish_structure_before_reversal", signal["quality_factors"])
        self.assertIn("lower_wick_rejection", signal["quality_factors"])
        self.assertIn("bullish_displacement", signal["quality_factors"])
        self.assertEqual(signal["quality_max_score"], 6)

    def test_missing_volume_does_not_reject_valid_breakout(self):
        rows = [dict(row, volume=None) for row in self.rows[:2]]
        rows.append(dict(candle(2, 103, 106, 102, 105.5), volume=None))
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertIsNone(signal["relative_breakout_volume"])
        self.assertEqual(signal["quality_max_score"], 6)

    def test_volume_available_adds_seventh_price_action_score_point(self):
        rows = self.rows + [candle(3, 103, 107, 102, 106)]
        rows[-1]["volume"] = 1500
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["quality_max_score"], 7)
        self.assertEqual(signal["relative_breakout_volume"], 1.5)

    def test_invalid_target_multiple_rejected(self):
        with self.assertRaises(ValueError):
            backtest_bullish_reversal_breakout(self.rows, 0)


if __name__ == "__main__":
    unittest.main()
