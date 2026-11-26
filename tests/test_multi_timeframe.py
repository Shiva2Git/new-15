import unittest
from unittest.mock import patch

import reversal_ai
from datetime import datetime
from zoneinfo import ZoneInfo

from multi_timeframe import aggregate_5m_to_15m, build_timeframe_payload, build_replay_timeframe_payload, get_timeframe_readiness
from oxion_replay import validate_replay_candidate
from reversal_ai import _price_action_payload

IST = ZoneInfo("Asia/Kolkata")


def candle(stamp, open_price=100, high=102, low=99, close=101, volume=1000):
    return {
        "timestamp": datetime.fromisoformat(stamp).replace(tzinfo=IST),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


class MultiTimeframeTests(unittest.TestCase):
    def setUp(self):
        self.cutoff = datetime.fromisoformat("2026-11-23T10:15:00+05:30")
        self.h1 = [
            candle("2026-11-20T09:15:00", 100, 105, 99, 104),
            candle("2026-11-20T10:15:00", 104, 106, 103, 105),
            candle("2026-11-20T11:15:00", 105, 107, 104, 106),
            candle("2026-11-20T12:15:00", 106, 108, 105, 107),
            candle("2026-11-20T13:15:00", 107, 109, 106, 108),
            candle("2026-11-23T09:15:00", 100, 105, 99, 104),
            candle("2026-11-23T10:15:00", 104, 107, 103, 106),
        ]
        self.m15 = [
            candle("2026-11-23T09:15:00"),
            candle("2026-11-23T09:30:00"),
            candle("2026-11-23T09:45:00"),
            candle("2026-11-23T10:00:00"),
        ]
        self.m5 = [
            candle("2026-11-23T09:45:00"),
            candle("2026-11-23T09:50:00"),
            candle("2026-11-23T09:55:00"),
            candle("2026-11-23T10:00:00"),
            candle("2026-11-23T10:05:00"),
            candle("2026-11-23T10:10:00", 100, 103, 99, 102),
            candle("2026-11-23T10:15:00", 102, 105, 101, 104),
        ]

    def test_aggregate_5m_to_15m_uses_three_complete_session_aligned_bars(self):
        rows = [
            candle("2026-11-23T09:15:00", 100, 102, 99, 101, 10),
            candle("2026-11-23T09:20:00", 101, 104, 100, 103, 20),
            candle("2026-11-23T09:25:00", 103, 105, 102, 104, 30),
            candle("2026-11-23T09:30:00", 104, 106, 103, 105, 40),
            candle("2026-11-23T09:35:00", 105, 107, 104, 106, 50),
            candle("2026-11-23T09:40:00", 106, 108, 105, 107, 60),
        ]
        result = aggregate_5m_to_15m(rows, datetime.fromisoformat("2026-11-23T09:45:00+05:30"))
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["timestamp"], "2026-11-23T09:15:00+05:30")
        self.assertEqual((result[0]["open"], result[0]["high"], result[0]["low"], result[0]["close"], result[0]["volume"]), (100.0, 105.0, 99.0, 104.0, 60))
        self.assertEqual(result[1]["timestamp"], "2026-11-23T09:30:00+05:30")
        self.assertEqual(result[1]["volume"], 150)

    def test_aggregate_5m_to_15m_drops_incomplete_or_missing_subcandles(self):
        rows = [
            candle("2026-11-23T09:15:00"),
            candle("2026-11-23T09:20:00"),
            candle("2026-11-23T09:30:00"),
            candle("2026-11-23T09:35:00"),
            candle("2026-11-23T09:40:00"),
        ]
        result = aggregate_5m_to_15m(rows, datetime.fromisoformat("2026-11-23T09:45:00+05:30"))
        self.assertEqual([item["timestamp"] for item in result], ["2026-11-23T09:30:00+05:30"])

    def test_payload_keeps_separate_timeframes_and_excludes_unfinished_candles(self):
        payload = build_timeframe_payload(
            "TEST", "Test Co", 4.5, self.h1, self.m15, self.m5, self.cutoff
        )
        self.assertIsNotNone(payload)
        self.assertEqual(set(payload["timeframes"]), {"1h", "15m", "5m"})
        self.assertEqual(len(payload["timeframes"]["1h"]), 6)
        self.assertEqual(len(payload["timeframes"]["15m"]), 4)
        self.assertEqual(
            payload["timeframes"]["5m"][-1]["timestamp"],
            "2026-11-23T10:10:00+05:30",
        )
        self.assertNotIn("candles", payload)

    def test_timeframe_readiness_reports_warmup_counts_without_building_ai_payload(self):
        readiness = get_timeframe_readiness(
            self.h1[:3], self.m15[:2], self.m5[:4], self.cutoff
        )
        self.assertFalse(readiness["ready"])
        self.assertEqual(readiness["counts"], {"1h": 3, "15m": 2, "5m": 4})
        self.assertEqual(readiness["missing"]["1h"], {"available": 3, "required": 6})
        self.assertEqual(readiness["missing"]["15m"], {"available": 2, "required": 4})
        self.assertEqual(readiness["missing"]["5m"], {"available": 4, "required": 6})
        payload = build_timeframe_payload(
            "TEST", "Test Co", 4.5, self.h1[:3], self.m15[:2], self.m5[:4], self.cutoff
        )
        self.assertIsNone(payload)

    def test_ready_timeframes_have_no_missing_requirements(self):
        readiness = get_timeframe_readiness(
            self.h1, self.m15, self.m5, self.cutoff
        )
        self.assertTrue(readiness["ready"])
        self.assertEqual(readiness["missing"], {})

    def test_missing_genuine_one_hour_feed_does_not_get_synthesized(self):
        payload = build_replay_timeframe_payload(
            "TEST", "Test Co", 4.5, [], self.m15, self.m5, self.cutoff
        )
        self.assertIsNone(payload)

    def test_replay_builder_uses_direct_one_hour_rows(self):
        payload = build_replay_timeframe_payload(
            "TEST", "Test Co", 4.5, self.h1, self.m15, self.m5, self.cutoff
        )
        self.assertIsNotNone(payload)
        self.assertEqual(payload["timeframes"]["1h"][-1]["open"], 100.0)
        self.assertEqual(payload["timeframes"]["1h"][-1]["close"], 104.0)

    def test_ai_whitelist_keeps_timeframes_and_removes_strategy_outputs(self):
        payload = _price_action_payload([{
            "symbol": "TEST",
            "company": "Test Co",
            "opening_gain_pct": 4.5,
            "strategy_1_signal": "BUY",
            "timeframes": {
                "1h": [{"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000, "strategy_signal": "BUY"}],
                "15m": [{"timestamp": "2026-11-23T10:00:00+05:30", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 500}],
                "5m": [{"timestamp": "2026-11-23T10:10:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 200}],
            },
        }])
        self.assertEqual(set(payload[0]["timeframes"]), {"1h", "15m", "5m"})
        self.assertNotIn("strategy_1_signal", payload[0])
        self.assertNotIn("strategy_signal", payload[0]["timeframes"]["1h"][0])

    def test_gemini_prompt_uses_professional_top_down_timeframes(self):
        stock = {
            "symbol": "TEST", "opening_gain_pct": 4.5,
            "timeframes": {
                "1h": [{"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}],
                "15m": [{"timestamp": "2026-11-23T10:00:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 500}],
                "5m": [{"timestamp": "2026-11-23T10:10:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 200}],
            },
        }
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "_complete", return_value=({"candidates": []}, "gemini-2.5-flash", {})
        ) as complete:
            reversal_ai.analyze_reversal_candidates([stock])
        system = complete.call_args.args[1][0]["content"]
        self.assertIn("1H", system)
        self.assertIn("15M", system)
        self.assertIn("5M", system)
        self.assertIn("professional institutional trader", system)
        self.assertIn("never synthesize", system.lower())

    def test_oxion_live_prompt_uses_same_professional_top_down_analysis(self):
        import oxion_client
        stock = {
            "symbol": "TEST", "opening_gain_pct": 4.5,
            "timeframes": {
                "1h": [{"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}],
                "15m": [{"timestamp": "2026-11-23T10:00:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 500}],
                "5m": [{"timestamp": "2026-11-23T10:10:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 200}],
            },
        }
        with patch.object(oxion_client, "_completion", return_value=({"candidates": []}, "oxion-model", {})) as complete:
            oxion_client.analyze_reversal_candidates([stock])
        system = complete.call_args.args[0][0]["content"]
        self.assertIn("1H", system)
        self.assertIn("15M", system)
        self.assertIn("5M", system)
        self.assertIn("Never synthesize missing timeframe data", system)
        self.assertIn("four existing strategy engines", system)

    def test_oxion_replay_prompt_is_top_down_and_point_in_time(self):
        import oxion_client
        stock = {
            "symbol": "TEST",
            "timeframes": {
                "1h": [{"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}],
                "15m": [{"timestamp": "2026-11-23T10:00:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 500}],
                "5m": [{"timestamp": "2026-11-23T10:10:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 200}],
            },
        }
        with patch.object(oxion_client, "_completion", return_value=({"candidates": []}, "oxion-model", {})) as complete:
            oxion_client.analyze_replay_reversal_candidates([stock], self.cutoff.isoformat())
        system = complete.call_args.args[0][0]["content"]
        self.assertIn("1H", system)
        self.assertIn("15M", system)
        self.assertIn("5M", system)
        self.assertIn("Never use future candles", system)

    def test_replay_buy_must_use_latest_completed_five_minute_trigger(self):
        stock = {
            "symbol": "TEST",
            "timeframes": {
                "1h": [
                    {"timestamp": "2026-11-20T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 4000},
                    {"timestamp": "2026-11-20T10:15:00+05:30", "open": 104, "high": 106, "low": 103, "close": 105, "volume": 3000},
                    {"timestamp": "2026-11-20T11:15:00+05:30", "open": 105, "high": 107, "low": 104, "close": 106, "volume": 3000},
                    {"timestamp": "2026-11-20T12:15:00+05:30", "open": 106, "high": 108, "low": 105, "close": 107, "volume": 3000},
                    {"timestamp": "2026-11-20T13:15:00+05:30", "open": 107, "high": 109, "low": 106, "close": 108, "volume": 3000},
                    {"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 4000}
                ],
                "15m": [
                    {"timestamp": "2026-11-23T09:15:00+05:30", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 400},
                    {"timestamp": "2026-11-23T09:30:00+05:30", "open": 101, "high": 103, "low": 100, "close": 102, "volume": 400},
                    {"timestamp": "2026-11-23T09:45:00+05:30", "open": 102, "high": 104, "low": 101, "close": 103, "volume": 400},
                    {"timestamp": "2026-11-23T10:00:00+05:30", "open": 103, "high": 104, "low": 101, "close": 102, "volume": 1000}
                ],
                "5m": [
                    {"timestamp": "2026-11-23T09:45:00+05:30", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 200},
                    {"timestamp": "2026-11-23T09:50:00+05:30", "open": 101, "high": 102, "low": 100, "close": 101, "volume": 200},
                    {"timestamp": "2026-11-23T09:55:00+05:30", "open": 101, "high": 103, "low": 100, "close": 102, "volume": 200},
                    {"timestamp": "2026-11-23T10:00:00+05:30", "open": 102, "high": 103, "low": 101, "close": 102, "volume": 200},
                    {"timestamp": "2026-11-23T10:05:00+05:30", "open": 102, "high": 103, "low": 100, "close": 101, "volume": 200},
                    {"timestamp": "2026-11-23T10:10:00+05:30", "open": 100, "high": 103, "low": 99, "close": 102, "volume": 300}
                ]
            },
        }
        candidate = {
            "symbol": "TEST", "decision": "BUY", "confidence": 85,
            "reversal_candle_time": "2026-11-23T10:10:00+05:30",
            "evidence_candle_times": ["2026-11-23T10:10:00+05:30"],
            "entry_price": 102, "stop_loss": 99, "target_1": 105, "target_2": 108,
            "rationale": "Bullish 1H context, 15M pullback and 5M reclaim.",
            "invalidation": "Below the 5M swing low.",
            "trend_structure": "1H higher low",
            "pullback_zone": "15M demand retest",
            "trigger_evidence": "5M bullish reclaim",
        }
        valid, reason = validate_replay_candidate(candidate, stock, self.cutoff)
        self.assertIsNone(reason)
        self.assertEqual(valid["reversal_candle_time"], "2026-11-23T10:10:00+05:30")

        candidate["reversal_candle_time"] = "2026-11-23T10:05:00+05:30"
        valid, reason = validate_replay_candidate(candidate, stock, self.cutoff)
        self.assertIsNone(valid)
        self.assertIn("latest completed 5M", reason)


if __name__ == "__main__":
    unittest.main()
