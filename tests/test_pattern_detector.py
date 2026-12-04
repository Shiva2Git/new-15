import unittest

from pattern_detector import detect_bullish_impulse_pause


class BullishImpulsePauseTests(unittest.TestCase):
    def setUp(self):
        self.bullish_bearish_pattern = [
            {"Open": 100.0, "High": 110.0, "Low": 99.0, "Close": 109.0},
            {"Open": 109.0, "High": 109.7, "Low": 108.7, "Close": 109.4},
            {"Open": 109.4, "High": 109.7, "Low": 108.7, "Close": 109.0},
        ]
        self.bearish_bullish_pattern = [
            self.bullish_bearish_pattern[0],
            self.bullish_bearish_pattern[2],
            self.bullish_bearish_pattern[1],
        ]

    def test_matches_bullish_bullish_bearish_pattern(self):
        result = detect_bullish_impulse_pause(self.bullish_bearish_pattern)
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bullish", "bearish"])

    def test_matches_bullish_bearish_bullish_pattern(self):
        result = detect_bullish_impulse_pause(self.bearish_bullish_pattern)
        self.assertTrue(result["matched"])
        self.assertEqual(result["candle_directions"], ["bullish", "bearish", "bullish"])

    def test_rejects_two_pause_candles_with_same_direction(self):
        candles = [*self.bullish_bearish_pattern]
        candles[2] = {"Open": 109.4, "High": 109.7, "Low": 108.7, "Close": 109.6}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_C3_NOT_OPPOSITE")

    def test_first_candle_must_be_bullish(self):
        candles = [*self.bullish_bearish_pattern]
        candles[0] = {"Open": 109.0, "High": 110.0, "Low": 99.0, "Close": 100.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_NOT_BULLISH")

    def test_first_candle_body_must_be_at_least_60_percent(self):
        candles = [*self.bullish_bearish_pattern]
        candles[0] = {"Open": 100.0, "High": 110.0, "Low": 99.0, "Close": 106.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_BODY_TOO_SMALL")

    def test_first_candle_wicks_must_each_be_at_most_20_percent(self):
        candles = [*self.bullish_bearish_pattern]
        candles[0] = {"Open": 100.0, "High": 110.0, "Low": 97.0, "Close": 109.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C1_WICK_TOO_LARGE")

    def test_pause_body_must_not_exceed_40_percent_even_if_setting_is_higher(self):
        candles = [*self.bullish_bearish_pattern]
        candles[1] = {"Open": 109.0, "High": 110.0, "Low": 108.0, "Close": 109.9}
        result = detect_bullish_impulse_pause(candles, pause_max_body_to_range=0.50)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_BODY_TOO_LARGE")

    def test_pause_wicks_must_each_be_at_most_30_percent(self):
        candles = [*self.bullish_bearish_pattern]
        candles[2] = {"Open": 109.4, "High": 110.0, "Low": 108.7, "Close": 109.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C3_WICK_TOO_LARGE")

    def test_rejects_neutral_pause_candle(self):
        candles = [*self.bullish_bearish_pattern]
        candles[1] = {"Open": 109.0, "High": 109.5, "Low": 108.5, "Close": 109.0}
        result = detect_bullish_impulse_pause(candles)
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "C2_C3_NOT_OPPOSITE")

    def test_requires_exactly_three_valid_candles(self):
        result = detect_bullish_impulse_pause(self.bullish_bearish_pattern[:2])
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "INVALID_CANDLES")


if __name__ == "__main__":
    unittest.main()
