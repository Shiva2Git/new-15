import unittest

from pattern_detector import detect_bullish_impulse_pause


class BullishImpulsePauseTests(unittest.TestCase):
    def setUp(self):
        self.valid_pattern = [
            {"Open": 100.0, "High": 110.0, "Low": 99.0, "Close": 109.0},
            {"Open": 109.0, "High": 109.7, "Low": 108.7, "Close": 109.4},
            {"Open": 109.4, "High": 109.7, "Low": 108.7, "Close": 109.0},
        ]

    def test_matches_bullish_impulse_and_two_small_pause_candles(self):
        result = detect_bullish_impulse_pause(self.valid_pattern)
        self.assertTrue(result["matched"])

    def test_second_pause_candle_must_also_be_small(self):
        candles = [*self.valid_pattern]
        candles[1] = {"Open": 109.0, "High": 112.0, "Low": 108.0, "Close": 111.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertIn("Candle 2", result["reason"])
        self.assertEqual(result["rejection_code"], "C2_BODY_TOO_LARGE")
        self.assertEqual(result["rejected_candle"], 2)

    def test_third_pause_candle_must_also_have_small_wicks(self):
        candles = [*self.valid_pattern]
        candles[2] = {"Open": 109.4, "High": 112.0, "Low": 108.7, "Close": 109.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertIn("Candle 3", result["reason"])
        self.assertEqual(result["rejection_code"], "C3_WICK_TOO_LARGE")
        self.assertEqual(result["rejected_candle"], 3)

    def test_first_candle_must_be_bullish(self):
        candles = [*self.valid_pattern]
        candles[0] = {"Open": 109.0, "High": 110.0, "Low": 99.0, "Close": 100.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertIn("not bullish", result["reason"])
        self.assertEqual(result["rejection_code"], "C1_NOT_BULLISH")
        self.assertEqual(result["rejected_candle"], 1)

    def test_pause_candles_may_be_bullish_or_bearish(self):
        result = detect_bullish_impulse_pause(self.valid_pattern)
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bullish", "bearish"])

    def test_rejects_neutral_pause_candle(self):
        candles = [*self.valid_pattern]
        candles[1] = {"Open": 109.0, "High": 109.5, "Low": 108.5, "Close": 109.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_NEUTRAL")

    def test_rejects_pause_candle_with_excessive_relative_range(self):
        candles = [*self.valid_pattern]
        candles[1] = {"Open": 109.0, "High": 112.0, "Low": 106.0, "Close": 109.2}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_RANGE_TOO_LARGE")

    def test_requires_exactly_three_valid_candles(self):
        result = detect_bullish_impulse_pause(self.valid_pattern[:2])
        self.assertFalse(result["matched"])


if __name__ == "__main__":
    unittest.main()
