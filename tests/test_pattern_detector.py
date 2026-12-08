import unittest

import pandas as pd

from pattern_detector import detect_bullish_breakout_combinations, detect_bullish_impulse_pause


class BullishImpulsePauseTests(unittest.TestCase):
    def setUp(self):
        self.c1 = {"Open": 100.0, "High": 112.0, "Low": 99.0, "Close": 110.0}
        self.small_bull = {"Open": 110.0, "High": 113.0, "Low": 109.0, "Close": 112.0}
        self.medium_bear = {"Open": 112.0, "High": 113.0, "Low": 106.0, "Close": 108.0}

    def test_bullish_c1_with_bullish_and_bearish_pause_candles(self):
        result = detect_bullish_impulse_pause([self.c1, self.small_bull, self.medium_bear])
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bullish", "bearish"])

    def test_both_pause_candles_can_be_bullish(self):
        result = detect_bullish_impulse_pause([self.c1, self.small_bull, self.small_bull])
        self.assertTrue(result["matched"])

    def test_both_pause_candles_can_be_bearish(self):
        bear = {"Open": 112.0, "High": 113.0, "Low": 109.0, "Close": 110.0}
        result = detect_bullish_impulse_pause([self.c1, bear, bear])
        self.assertTrue(result["matched"])

    def test_pause_candles_can_have_large_wicks(self):
        c2 = {"Open": 110.0, "High": 115.0, "Low": 100.0, "Close": 111.0}
        c3 = {"Open": 111.0, "High": 116.0, "Low": 101.0, "Close": 109.0}
        result = detect_bullish_impulse_pause([self.c1, c2, c3])
        self.assertTrue(result["matched"])

    def test_no_fibonacci_restriction_on_pause_lows(self):
        c2 = {"Open": 110.0, "High": 111.0, "Low": 90.0, "Close": 109.0}
        c3 = {"Open": 109.0, "High": 110.0, "Low": 95.0, "Close": 108.0}
        result = detect_bullish_impulse_pause([self.c1, c2, c3])
        self.assertTrue(result["matched"])

    def test_rejects_pause_body_equal_to_c1_body(self):
        c2 = {"Open": 100.0, "High": 112.0, "Low": 99.0, "Close": 110.0}
        result = detect_bullish_impulse_pause([self.c1, c2, self.small_bull])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_BODY_NOT_SMALLER_THAN_C1")

    def test_rejects_pause_body_larger_than_c1_body(self):
        c3 = {"Open": 110.0, "High": 122.0, "Low": 109.0, "Close": 121.0}
        result = detect_bullish_impulse_pause([self.c1, self.small_bull, c3])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C3_BODY_NOT_SMALLER_THAN_C1")

    def test_first_candle_must_be_bullish(self):
        bearish = {"Open": 110.0, "High": 112.0, "Low": 99.0, "Close": 100.0}
        result = detect_bullish_impulse_pause([bearish, self.small_bull, self.medium_bear])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_NOT_BULLISH")

    def test_requires_three_valid_candles(self):
        result = detect_bullish_impulse_pause([self.c1, self.small_bull])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "INVALID_CANDLES")


class BullishBreakoutTests(unittest.TestCase):
    def test_large_wicks_do_not_disqualify_consolidation_or_breakout(self):
        rows = [
            [100, 112, 99, 110, 50000],
            [110, 115, 99, 109, 30000],
            [109, 114, 108, 113, 50000],
        ]
        frame = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
        frame.index = pd.date_range("2026-01-01 09:15", periods=3, freq="15min")
        matches = detect_bullish_breakout_combinations(frame)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["consolidation_count"], 1)
        self.assertEqual(matches[0]["price"], 113.0)


if __name__ == "__main__":
    unittest.main()
