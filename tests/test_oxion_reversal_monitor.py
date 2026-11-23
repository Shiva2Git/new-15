import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from oxion_reversal_monitor import _validate_candidate

IST = ZoneInfo("Asia/Kolkata")


class OxionReversalValidationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 23, 12, 0, tzinfo=IST)
        self.stock = {"symbol": "PGIL", "company": "Pearl Global", "gain_pct": 6.03}
        self.reversal_time = self.now - timedelta(minutes=45)
        self.candles = [
            {"timestamp": self.reversal_time, "open": 100, "high": 103, "low": 98, "close": 102, "volume": 1000},
            {"timestamp": self.reversal_time + timedelta(minutes=15), "open": 102, "high": 105, "low": 101, "close": 104, "volume": 1200},
            {"timestamp": self.reversal_time + timedelta(minutes=30), "open": 104, "high": 106, "low": 103, "close": 105, "volume": 1500},
        ]
        self.candidate = {
            "symbol": "PGIL", "decision": "BUY", "confidence": 85,
            "reversal_type": "Bullish pullback and reclaim",
            "trend_structure": "Higher high followed by higher low after bullish impulse.",
            "pullback_zone": "Retest of prior breakout support between 101 and 103.",
            "trigger_evidence": "Latest completed candle rejected 103 and closed at 105.",
            "reversal_candle_time": self.reversal_time.isoformat(),
            "evidence_candle_times": [self.reversal_time.isoformat()],
            "entry_price": 105, "stop_loss": 98, "target_1": 112, "target_2": 119,
            "rationale": "Completed candle reclaimed support with bullish displacement.",
            "invalidation": "A completed 15-minute close below 98 invalidates the setup.",
        }

    def test_valid_candidate_passes(self):
        result, error = _validate_candidate(self.candidate, self.stock, self.candles, self.now)
        self.assertIsNone(error)
        self.assertEqual(result["confidence"], 85)
        self.assertEqual(result["entry_price"], 105)


    def test_buy_without_pullback_evidence_is_rejected(self):
        candidate = dict(self.candidate, pullback_zone="")
        self.assertIn("pullback zone", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_wrong_symbol_rejected(self):
        candidate = dict(self.candidate, symbol="OTHER")
        self.assertIn("does not match", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_low_confidence_rejected(self):
        candidate = dict(self.candidate, confidence=74)
        self.assertIn("below", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_invalid_long_risk_order_rejected(self):
        candidate = dict(self.candidate, stop_loss=106)
        self.assertIn("valid long setup", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_unprovided_reversal_timestamp_rejected(self):
        candidate = dict(self.candidate, reversal_candle_time=(self.reversal_time - timedelta(minutes=15)).isoformat())
        self.assertIn("not in the supplied", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_stale_reversal_rejected(self):
        candidate = dict(self.candidate, reversal_candle_time=(self.reversal_time - timedelta(minutes=60)).isoformat())
        self.assertIn("not in the supplied", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_entry_too_far_from_latest_price_rejected(self):
        candidate = dict(self.candidate, entry_price=90, stop_loss=80, target_1=100, target_2=110)
        self.assertIn("moved too far", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])

    def test_evidence_timestamp_must_be_supplied(self):
        candidate = dict(self.candidate, evidence_candle_times=["2026-11-23T11:00:00+05:30"])
        self.assertIn("not in supplied", _validate_candidate(candidate, self.stock, self.candles, self.now)[1])


if __name__ == "__main__":
    unittest.main()
