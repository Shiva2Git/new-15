import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import _is_rate_limit_error as _angelone_is_rate_limit_error
from oxion_reversal_monitor import _completed_one_hour_candles, _download_yfinance_candles, _get_candles_with_yfinance_fallback, _validate_candidate

IST = ZoneInfo("Asia/Kolkata")


class OxionReversalValidationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 23, 12, 0, tzinfo=IST)
        self.stock = {"symbol": "PGIL", "company": "Pearl Global", "gain_pct": 6.03}
        self.reversal_time = self.now - timedelta(minutes=5)
        self.candles_15m = [
            {"timestamp": self.now - timedelta(minutes=45), "open": 100, "high": 103, "low": 98, "close": 102, "volume": 1000},
            {"timestamp": self.now - timedelta(minutes=30), "open": 102, "high": 105, "low": 101, "close": 104, "volume": 1200},
            {"timestamp": self.now - timedelta(minutes=15), "open": 104, "high": 106, "low": 103, "close": 105, "volume": 1500},
        ]
        self.candles_5m = [
            {"timestamp": self.now - timedelta(minutes=10), "open": 104, "high": 106, "low": 103, "close": 105, "volume": 700},
            {"timestamp": self.reversal_time, "open": 105, "high": 108, "low": 104, "close": 107, "volume": 900},
        ]
        self.candidate = {
            "symbol": "PGIL", "decision": "BUY", "confidence": 85,
            "reversal_type": "Bullish pullback and reclaim",
            "trend_structure": "Higher high followed by higher low after bullish impulse.",
            "pullback_zone": "Retest of prior breakout support between 101 and 103.",
            "trigger_evidence": "Latest completed 5M candle rejected 104 and closed at 107.",
            "reversal_candle_time": self.reversal_time.isoformat(),
            "evidence_candle_times": [self.reversal_time.isoformat()],
            "entry_price": 107, "stop_loss": 103, "target_1": 112, "target_2": 119,
            "rationale": "Completed 5M candle reclaimed support with bullish displacement.",
            "invalidation": "A completed close below 103 invalidates the setup.",
        }

    def validate(self, candidate):
        return _validate_candidate(candidate, self.stock, self.candles_15m, self.candles_5m, self.now)

    def test_live_hourly_context_keeps_prior_sessions_and_excludes_open_hour(self):
        previous_day = self.now.replace(day=20, hour=13, minute=15)
        rows = [
            [previous_day.isoformat(), 100, 105, 99, 104, 1000],
            [(self.now - timedelta(hours=1)).isoformat(), 104, 108, 103, 107, 1200],
            [(self.now - timedelta(minutes=30)).isoformat(), 107, 110, 106, 109, 1500],
        ]
        completed = _completed_one_hour_candles(rows, self.now)
        self.assertEqual(len(completed), 2)
        self.assertEqual(completed[0]["timestamp"], previous_day)
        self.assertEqual(completed[-1]["timestamp"], self.now - timedelta(hours=1))

    def test_yfinance_fallback_converts_intraday_rows_to_smartapi_shape(self):
        import pandas as pd
        from unittest.mock import patch
        frame = pd.DataFrame(
            {"Open": [100.0], "High": [102.0], "Low": [99.0], "Close": [101.0], "Volume": [1234]},
            index=pd.DatetimeIndex(["2026-11-23 09:15:00"], tz="Asia/Kolkata"),
        )
        with patch("oxion_reversal_monitor.yf.download", return_value=frame):
            rows = _download_yfinance_candles("PGIL", "5m", self.now)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "2026-11-23T09:15:00+05:30")
        self.assertEqual(rows[0][1:], [100.0, 102.0, 99.0, 101.0, 1234])

    def test_rate_limited_angelone_fetch_uses_yfinance_fallback(self):
        from unittest.mock import patch
        fallback_rows = [["2026-11-23T09:15:00+05:30", 100, 102, 99, 101, 1000]]
        with patch("oxion_reversal_monitor._download_yfinance_candles", return_value=fallback_rows):
            rows, source = _get_candles_with_yfinance_fallback(
                lambda: (_ for _ in ()).throw(RuntimeError("Angel One temporarily rate-limited")),
                "PGIL", "5m", self.now
            )
        self.assertEqual(rows, fallback_rows)
        self.assertIn("Yahoo Finance fallback", source)

    def test_non_rate_limit_angelone_error_does_not_silently_switch_provider(self):
        from unittest.mock import patch
        with patch("oxion_reversal_monitor._download_yfinance_candles") as fallback:
            with self.assertRaisesRegex(RuntimeError, "invalid token"):
                _get_candles_with_yfinance_fallback(
                    lambda: (_ for _ in ()).throw(RuntimeError("invalid token")),
                    "PGIL", "5m", self.now
                )
        fallback.assert_not_called()

    def test_angelone_provider_recognizes_hyphenated_rate_limit_message(self):
        self.assertTrue(_angelone_is_rate_limit_error("Angel One temporarily rate-limited the ONE_HOUR chart request."))
        self.assertTrue(_angelone_is_rate_limit_error("Angel One shared cooldown is active."))

    def test_rate_limit_error_is_classified_as_deferred_data(self):
        from oxion_reversal_monitor import _is_rate_limit_error
        self.assertTrue(_is_rate_limit_error("Angel One temporarily rate-limited the ONE_HOUR chart request."))
        self.assertTrue(_is_rate_limit_error("Angel One shared cooldown is active."))
        self.assertFalse(_is_rate_limit_error("Invalid OHLC candle response."))

    def test_valid_candidate_passes(self):
        result, error = self.validate(self.candidate)
        self.assertIsNone(error)
        self.assertEqual(result["confidence"], 85)
        self.assertEqual(result["entry_price"], 107)

    def test_buy_without_pullback_evidence_is_rejected(self):
        candidate = dict(self.candidate, pullback_zone="")
        self.assertIn("pullback zone", self.validate(candidate)[1])

    def test_wrong_symbol_rejected(self):
        candidate = dict(self.candidate, symbol="OTHER")
        self.assertIn("does not match", self.validate(candidate)[1])

    def test_low_confidence_rejected(self):
        candidate = dict(self.candidate, confidence=74)
        self.assertIn("below", self.validate(candidate)[1])

    def test_invalid_long_risk_order_rejected(self):
        candidate = dict(self.candidate, stop_loss=108)
        self.assertIn("valid long setup", self.validate(candidate)[1])

    def test_unprovided_reversal_timestamp_rejected(self):
        candidate = dict(self.candidate, reversal_candle_time=(self.reversal_time - timedelta(minutes=5)).isoformat())
        self.assertIn("latest completed 5-minute", self.validate(candidate)[1])

    def test_stale_reversal_rejected(self):
        candidate = dict(self.candidate, reversal_candle_time=(self.reversal_time - timedelta(minutes=60)).isoformat())
        self.assertIn("not in the supplied completed 5-minute", self.validate(candidate)[1])

    def test_entry_too_far_from_latest_price_rejected(self):
        candidate = dict(self.candidate, entry_price=90, stop_loss=80, target_1=100, target_2=110)
        self.assertIn("moved too far", self.validate(candidate)[1])

    def test_evidence_timestamp_must_be_supplied(self):
        candidate = dict(self.candidate, evidence_candle_times=["2026-11-23T11:00:00+05:30"])
        self.assertIn("Evidence timestamps", self.validate(candidate)[1])


if __name__ == "__main__":
    unittest.main()
