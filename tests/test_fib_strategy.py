import unittest

import base64\n\nfrom constant import _decode_telegram_token\nfrom fib_strategy import calculate_fib_levels, detect_bullish_sweep, detect_bullish_sweeps

class TelegramTokenDecodeTests(unittest.TestCase):
    def test_decodes_base64_bot_token(self):
        token = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
        encoded = base64.b64encode(token.encode()).decode()
        self.assertEqual(_decode_telegram_token(encoded, explicitly_base64=True), token)

    def test_accepts_plaintext_token_for_legacy_kite_compatibility(self):
        token = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
        self.assertEqual(_decode_telegram_token(token), token)

    def test_rejects_invalid_explicit_base64(self):
        with self.assertRaises(RuntimeError):
            _decode_telegram_token("not-a-valid-token", explicitly_base64=True)


class FibonacciSweepTests(unittest.TestCase):
    def setUp(self):
        self.levels = calculate_fib_levels(100, 120)

    def test_opening_impulse_fibonacci_levels(self):
        self.assertAlmostEqual(self.levels[0.50], 110.0)
        self.assertAlmostEqual(self.levels[0.618], 107.64)
        self.assertAlmostEqual(self.levels[0.786], 104.28)

    def test_single_level_sweep_and_reclaim(self):
        candle = {
            "timestamp": None, "open": 108.0, "high": 111.0,
            "low": 107.0, "close": 109.0
        }
        signal = detect_bullish_sweep(candle, self.levels)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["fib_ratio"], 0.618)

    def test_deepest_level_wins_when_multiple_are_swept(self):
        candle = {
            "timestamp": None, "open": 105.0, "high": 111.0,
            "low": 103.0, "close": 110.5
        }
        signal = detect_bullish_sweep(candle, self.levels)
        self.assertEqual(signal["fib_ratio"], 0.786)
        self.assertEqual(len(signal["swept_levels"]), 3)

    def test_every_swept_level_is_returned_for_individual_alerts(self):
        candle = {
            "timestamp": None, "open": 105.0, "high": 111.0,
            "low": 103.0, "close": 110.5
        }
        signals = detect_bullish_sweeps(candle, self.levels)
        self.assertEqual([signal["fib_ratio"] for signal in signals], [0.50, 0.618, 0.786])
        self.assertEqual(len(signals), 3)

    def test_no_alert_when_close_fails_to_reclaim(self):
        candle = {
            "timestamp": None, "open": 108.0, "high": 109.0,
            "low": 107.0, "close": 107.0
        }
        self.assertIsNone(detect_bullish_sweep(candle, self.levels))

if __name__ == "__main__":
    unittest.main()
