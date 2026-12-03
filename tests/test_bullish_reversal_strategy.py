import unittest
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from bullish_reversal_strategy import (
    backtest_bullish_reversal_breakout,
    detect_bullish_reversal_breakout,
)

IST = ZoneInfo("Asia/Kolkata")
DAY = date(2026, 11, 20)


def candle(offset, open_price, high, low, close, volume=1000):
    return {
        "timestamp": datetime.combine(DAY, time(9, 15), tzinfo=IST) + timedelta(minutes=15 * offset),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def valid_price_action_sequence():
    return [
        candle(0, 100, 105, 99, 104),
        candle(1, 104, 104.5, 102, 103),
        candle(2, 103, 103.5, 100.5, 101),
        candle(3, 101, 102, 99.8, 100),
        candle(4, 100.5, 101.5, 99.3, 101.3),
        candle(5, 101.3, 104.5, 101.8, 104),
        candle(6, 104, 104.6, 103.4, 104.2),
    ]


class BullishReversalStrategyTests(unittest.TestCase):
    def setUp(self):
        self.eligibility = {
            "timestamp": datetime.combine(DAY, time(9, 15), tzinfo=IST),
            "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000,
        }

    def test_full_price_action_sequence_confirms_on_retest_hold(self):
        signal = detect_bullish_reversal_breakout(
            valid_price_action_sequence(), eligibility_candle=self.eligibility
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal["rejection_candle_time"].time(), time(10, 15))
        self.assertEqual(signal["structure_shift_time"].time(), time(10, 30))
        self.assertEqual(signal["retest_candle_time"].time(), time(10, 45))
        self.assertEqual(signal["breakout_level"], 103.5)
        self.assertEqual(signal["entry_level"], 104.2)
        self.assertEqual(signal["invalidation_level"], 99.3)

    def test_no_signal_without_bearish_structure(self):
        rows = valid_price_action_sequence()
        rows[2] = candle(2, 103, 107, 100.5, 101)
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_no_signal_without_support_rejection(self):
        rows = valid_price_action_sequence()
        rows[4] = candle(4, 100.5, 102, 100.2, 100.8)
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_no_signal_without_bullish_market_structure_shift(self):
        rows = valid_price_action_sequence()[:5] + [
            candle(5, 101.3, 103, 101.8, 102.8),
            candle(6, 102.8, 103.2, 102.5, 103),
        ]
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_failed_retest_does_not_trigger(self):
        rows = valid_price_action_sequence()[:6] + [candle(6, 104, 104.2, 102.8, 103.2)]
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_retest_cannot_break_rejection_low(self):
        rows = valid_price_action_sequence()[:6] + [candle(6, 104, 104.6, 99.2, 104.2)]
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_opening_15m_gain_filter_is_mandatory(self):
        invalid = dict(self.eligibility, close=102.99)
        self.assertIsNone(detect_bullish_reversal_breakout(
            valid_price_action_sequence(), eligibility_candle=invalid
        ))

    def test_entry_is_not_issued_before_retest(self):
        rows = valid_price_action_sequence()[:6]
        self.assertIsNone(detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility))

    def test_backtest_uses_retest_close_and_rejection_low_stop(self):
        rows = valid_price_action_sequence() + [candle(7, 104.2, 107, 104, 106.5)]
        result = backtest_bullish_reversal_breakout(
            rows, 2.0, eligibility_candle=self.eligibility
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["entry_price"], 104.2)
        self.assertEqual(result["stop_price"], 99.3)
        self.assertAlmostEqual(result["target_price"], 114.0)
        self.assertEqual(result["outcome"], "End of session")

    def test_missing_volume_does_not_block_price_action_signal(self):
        rows = [dict(row, volume=None) for row in valid_price_action_sequence()]
        signal = detect_bullish_reversal_breakout(rows, eligibility_candle=self.eligibility)
        self.assertIsNotNone(signal)
        self.assertIsNone(signal["relative_breakout_volume"])
        self.assertEqual(signal["quality_max_score"], 6)

    def test_invalid_target_multiple_rejected(self):
        with self.assertRaises(ValueError):
            backtest_bullish_reversal_breakout(valid_price_action_sequence(), 0)


if __name__ == "__main__":
    unittest.main()
