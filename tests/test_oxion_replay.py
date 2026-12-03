import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from oxion_replay import build_replay_stock_payload, validate_replay_candidate

IST = ZoneInfo("Asia/Kolkata")


class OxionReplayTests(unittest.TestCase):
    def setUp(self):
        self.current = datetime(2026, 11, 23, 10, 30, tzinfo=IST)
        self.rows = [
            {"timestamp": self.current - timedelta(minutes=45), "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1000},
            {"timestamp": self.current - timedelta(minutes=30), "open": 101, "high": 103, "low": 100, "close": 102, "volume": 1100},
            {"timestamp": self.current - timedelta(minutes=15), "open": 102, "high": 104, "low": 101, "close": 103, "volume": 1200},
            {"timestamp": self.current, "open": 103, "high": 106, "low": 102, "close": 105, "volume": 1600},
            {"timestamp": self.current + timedelta(minutes=15), "open": 105, "high": 110, "low": 104, "close": 109, "volume": 1800},
        ]
        self.stock = build_replay_stock_payload("PGIL", "Pearl Global", 6.03, self.rows, self.current)
        self.candidate = {
            "symbol": "PGIL", "decision": "BUY", "confidence": 86,
            "reversal_type": "Bullish pullback and reclaim",
            "trend_structure": "Higher high followed by higher low after bullish impulse.",
            "pullback_zone": "Retest of prior breakout support between 102 and 104.",
            "trigger_evidence": "Current completed candle reclaimed 104 with bullish displacement.",
            "reversal_candle_time": self.current.isoformat(),
            "evidence_candle_times": [
                (self.current - timedelta(minutes=15)).isoformat(),
                self.current.isoformat(),
            ],
            "entry_price": 105, "stop_loss": 102, "target_1": 108, "target_2": 111,
            "rationale": "The current completed candle reclaimed the prior low with bullish displacement.",
            "invalidation": "A close below 102 invalidates the setup.",
        }

    def test_payload_excludes_future_candles(self):
        payload = build_replay_stock_payload("PGIL", "Pearl Global", 6.03, self.rows, self.current)
        self.assertEqual(len(payload["candles"]), 4)
        self.assertEqual(payload["candles"][-1]["timestamp"], self.current.isoformat())

    def test_valid_current_candle_buy_passes(self):
        result, error = validate_replay_candidate(self.candidate, self.stock, self.current)
        self.assertIsNone(error)
        self.assertEqual(result["confidence"], 86)
        self.assertEqual(result["target_2"], 111)

    def test_delayed_or_future_signal_rejected(self):
        for stamp in (self.current - timedelta(minutes=15), self.current + timedelta(minutes=15)):
            candidate = dict(self.candidate, reversal_candle_time=stamp.isoformat())
            self.assertIn("current replay candle", validate_replay_candidate(candidate, self.stock, self.current)[1])

    def test_unknown_evidence_candle_rejected(self):
        candidate = dict(self.candidate, evidence_candle_times=[(self.current + timedelta(minutes=15)).isoformat()])
        self.assertIn("not visible", validate_replay_candidate(candidate, self.stock, self.current)[1])


    def test_buy_without_pullback_evidence_is_rejected(self):
        candidate = dict(self.candidate, pullback_zone="")
        self.assertIn("pullback zone", validate_replay_candidate(candidate, self.stock, self.current)[1])

    def test_wrong_symbol_rejected(self):
        candidate = dict(self.candidate, symbol="OTHER")
        self.assertIn("does not match", validate_replay_candidate(candidate, self.stock, self.current)[1])

    def test_low_confidence_rejected(self):
        candidate = dict(self.candidate, confidence=74)
        self.assertIn("below", validate_replay_candidate(candidate, self.stock, self.current)[1])

    def test_invalid_stop_and_target_order_rejected(self):
        candidate = dict(self.candidate, stop_loss=106)
        self.assertIn("valid long setup", validate_replay_candidate(candidate, self.stock, self.current)[1])


if __name__ == "__main__":
    unittest.main()
