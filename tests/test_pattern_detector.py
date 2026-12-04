import unittest

from pattern_detector import detect_bullish_impulse_pause


class BullishImpulsePauseTests(unittest.TestCase):
    def setUp(self):
        self.c1 = {"Open": 100.0, "High": 110.0, "Low": 99.0, "Close": 109.0}
        # Candle 1's 0.5 Fib level is 104.5. Both pause candles hold above it.
        self.valid = [
            self.c1,
            {"Open": 109.0, "High": 109.7, "Low": 108.7, "Close": 109.4},
            {"Open": 109.4, "High": 109.7, "Low": 108.7, "Close": 109.0},
        ]

    def test_matches_bullish_then_bullish_bearish(self):
        result = detect_bullish_impulse_pause(self.valid)
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bullish", "bearish"])
        self.assertEqual(result["fib_0_5"], 104.5)

    def test_matches_bullish_then_bearish_bullish(self):
        candles = [self.c1, self.valid[2], self.valid[1]]
        result = detect_bullish_impulse_pause(candles)
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bearish", "bullish"])

    def test_matches_pause_candles_with_same_colour(self):
        candles = [self.c1, self.valid[1], {"Open": 109.0, "High": 109.7, "Low": 108.7, "Close": 109.3}]
        result = detect_bullish_impulse_pause(candles)
        self.assertTrue(result["matched"])

    def test_rejects_candle_2_wick_below_half_fib_even_if_close_is_above(self):
        candles = [self.c1, {"Open": 109.0, "High": 109.7, "Low": 104.4, "Close": 109.4}, self.valid[2]]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_BROKE_FIB_0_5")

    def test_rejects_candle_3_wick_below_half_fib(self):
        candles = [self.c1, self.valid[1], {"Open": 109.4, "High": 109.7, "Low": 104.4, "Close": 109.0}]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C3_BROKE_FIB_0_5")

    def test_touching_half_fib_without_break_is_allowed(self):
        candles = [self.c1, {"Open": 109.0, "High": 109.7, "Low": 104.5, "Close": 109.4}, self.valid[2]]
        result = detect_bullish_impulse_pause(candles)
        self.assertTrue(result["matched"])

    def test_first_candle_must_be_bullish(self):
        candles = [{"Open": 109.0, "High": 110.0, "Low": 99.0, "Close": 100.0}, *self.valid[1:]]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_NOT_BULLISH")

    def test_first_candle_body_must_be_at_least_60_percent(self):
        candles = [{"Open": 100.0, "High": 110.0, "Low": 99.0, "Close": 106.0}, *self.valid[1:]]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_BODY_TOO_SMALL")

    def test_first_candle_wicks_must_each_be_at_most_20_percent(self):
        candles = [{"Open": 100.0, "High": 110.0, "Low": 97.0, "Close": 109.0}, *self.valid[1:]]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_WICK_TOO_LARGE")

    def test_pause_body_must_not_exceed_40_percent_even_if_setting_is_higher(self):
        candles = [self.c1, {"Open": 109.0, "High": 110.0, "Low": 108.0, "Close": 109.9}, self.valid[2]]
        result = detect_bullish_impulse_pause(candles, pause_max_body_to_range=0.50)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_BODY_TOO_LARGE")

    def test_pause_wicks_must_each_be_at_most_30_percent(self):
        candles = [self.c1, self.valid[1], {"Open": 109.4, "High": 110.0, "Low": 108.7, "Close": 109.0}]
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C3_WICK_TOO_LARGE")

    def test_neutral_pause_candle_is_allowed_if_it_holds_fib(self):
        candles = [self.c1, {"Open": 109.0, "High": 109.5, "Low": 108.5, "Close": 109.0}, self.valid[2]]
        result = detect_bullish_impulse_pause(candles)
        self.assertTrue(result["matched"])

    def test_requires_exactly_three_valid_candles(self):
        result = detect_bullish_impulse_pause(self.valid[:2])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "INVALID_CANDLES")


if __name__ == "__main__":
    unittest.main()
