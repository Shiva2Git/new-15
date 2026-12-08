import unittest

import pandas as pd

from pattern_detector import detect_bullish_impulse_pause, detect_bullish_breakout_combinations


class CandleFilterTests(unittest.TestCase):
    def test_impulse_body_ratio_is_enforced(self):
        candles = [
            {"Open": 100, "High": 110, "Low": 99, "Close": 105},
            {"Open": 105, "High": 107, "Low": 104, "Close": 106},
            {"Open": 106, "High": 108, "Low": 105, "Close": 107},
        ]
        result = detect_bullish_impulse_pause(candles, {
            "impulse_min_body_to_range": 0.70,
        })
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "BODY_RATIO_BELOW_IMPULSE_MIN")

    def test_pause_large_upper_wick_is_rejected(self):
        candles = [
            {"Open": 100, "High": 112, "Low": 99, "Close": 110},
            {"Open": 110, "High": 115, "Low": 109, "Close": 111},
            {"Open": 111, "High": 112, "Low": 110, "Close": 111.5},
        ]
        result = detect_bullish_impulse_pause(candles, {
            "pause_max_each_wick_to_range": 0.20,
        })
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "UPPER_WICK_ABOVE_MAX")

    def test_pause_body_ratio_is_enforced(self):
        candles = [
            {"Open": 100, "High": 112, "Low": 99, "Close": 110},
            {"Open": 110, "High": 112, "Low": 109, "Close": 111.5},
            {"Open": 111.5, "High": 113, "Low": 111, "Close": 112},
        ]
        result = detect_bullish_impulse_pause(candles, {
            "pause_max_body_to_range": 0.20,
        })
        self.assertFalse(result["matched"])
        self.assertEqual(result["rejection_code"], "BODY_RATIO_ABOVE_PAUSE_MAX")

    def test_looser_wick_threshold_accepts_pause(self):
        candles = [
            {"Open": 100, "High": 112, "Low": 99, "Close": 110},
            {"Open": 110, "High": 115, "Low": 109, "Close": 111},
            {"Open": 111, "High": 112, "Low": 110, "Close": 111.5},
        ]
        result = detect_bullish_impulse_pause(candles, {
            "pause_max_each_wick_to_range": 0.80,
        })
        self.assertTrue(result["matched"])

    def test_breakout_detector_applies_pause_wick_limit(self):
        rows = [
            [100, 112, 99, 110, 50000],
            [110, 115, 108, 109, 30000],
            [109, 112, 108, 110, 30000],
            [110, 114, 109, 113, 50000],
        ]
        frame = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
        frame.index = pd.date_range("2026-01-01 09:15", periods=4, freq="15min")
        strict = detect_bullish_breakout_combinations(frame, filters={
            "pause_max_each_wick_to_range": 0.10,
        })
        relaxed = detect_bullish_breakout_combinations(frame, filters={
            "pause_max_each_wick_to_range": 0.80,
        })
        self.assertEqual(strict, [])
        self.assertTrue(relaxed)


if __name__ == "__main__":
    unittest.main()
