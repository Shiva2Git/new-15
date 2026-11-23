import unittest
from unittest.mock import Mock, patch

import reversal_ai


class GeminiProviderTests(unittest.TestCase):
    def test_gemini_35_flash_lite_is_default_model(self):
        self.assertEqual(reversal_ai.GEMINI_DEFAULT_MODEL, "gemini-3.5-flash-lite")

    def test_gemini_is_default_provider(self):
        with patch.object(reversal_ai, "get_app_setting", return_value=None):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "Gemini")

    def test_oxionai_can_be_selected(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="OxionAI"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "OxionAI")

    @patch("reversal_ai.requests.get")
    def test_model_discovery_keeps_generate_content_models(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "models": [
                {"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
            ]
        }
        get.return_value = response
        with patch.object(reversal_ai, "_secret", return_value="test-key"):
            models = reversal_ai.get_gemini_models()
        self.assertEqual([item["id"] for item in models], ["gemini-2.5-flash"])

    def test_paid_pro_secret_is_ignored_for_free_default(self):
        with patch.object(reversal_ai, "_secret", side_effect=lambda name, default="": "gemini-3.1-pro-preview" if name == "GEMINI_MODEL" else "test-key"), patch.object(
            reversal_ai, "get_gemini_models", return_value=[
                {"id": "gemini-3.1-pro-preview"},
                {"id": "gemini-3.5-flash-lite"},
                {"id": "gemini-3.1-flash-lite"},
            ]
        ):
            self.assertEqual(reversal_ai.resolve_gemini_model(), "gemini-3.5-flash-lite")

    def test_free_model_falls_back_when_preferred_model_unavailable(self):
        with patch.object(reversal_ai, "_secret", side_effect=lambda name, default="": "gemini-missing" if name == "GEMINI_MODEL" else "test-key"), patch.object(
            reversal_ai, "get_gemini_models", return_value=[{"id": "gemini-3.1-flash-lite"}]
        ):
            self.assertEqual(reversal_ai.resolve_gemini_model(), "gemini-3.1-flash-lite")

    @patch("reversal_ai.requests.post")
    def test_gemini_completion_parses_structured_json(self, post):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"candidates": []}'}]}}],
            "usageMetadata": {"totalTokenCount": 12},
        }
        post.return_value = response
        with patch.object(reversal_ai, "_secret", side_effect=lambda name, default="": "test-key" if name == "GEMINI_API_KEY" else "gemini-2.5-flash"), patch.object(
            reversal_ai, "get_gemini_models", return_value=[{"id": "gemini-2.5-flash"}]
        ):
            result, model, usage = reversal_ai._gemini_completion([
                {"role": "system", "content": "Return JSON"},
                {"role": "user", "content": "Hello"},
            ])
        self.assertEqual(result, {"candidates": []})
        self.assertEqual(model, "gemini-2.5-flash")
        self.assertEqual(usage["totalTokenCount"], 12)
        self.assertIn(":generateContent", post.call_args.args[0])

    @patch("reversal_ai.time.sleep")
    @patch("reversal_ai.requests.post")
    def test_gemini_completion_retries_temporary_503(self, post, sleep):
        overloaded = Mock()
        overloaded.ok = False
        overloaded.status_code = 503
        overloaded.text = "temporarily overloaded"
        recovered = Mock()
        recovered.ok = True
        recovered.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"candidates": []}'}]}}],
            "usageMetadata": {},
        }
        post.side_effect = [overloaded, recovered]
        with patch.object(reversal_ai, "_secret", side_effect=lambda name, default="": "test-key" if name == "GEMINI_API_KEY" else "gemini-3.8-flash"), patch.object(
            reversal_ai, "get_gemini_models", return_value=[{"id": "gemini-3.8-flash"}]
        ):
            result, model, _ = reversal_ai._gemini_completion([
                {"role": "system", "content": "Return JSON"},
                {"role": "user", "content": "Hello"},
            ])
        self.assertEqual(result, {"candidates": []})
        self.assertEqual(model, "gemini-3.8-flash")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_live_gemini_failure_uses_oxion_backup_when_enabled(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "get_oxion_backup_enabled", return_value=True
        ), patch.object(reversal_ai, "_complete", side_effect=RuntimeError("Gemini unavailable")), patch(
            "oxion_client.analyze_reversal_candidates", return_value={"candidates": [], "model": "oxion-model"}
        ) as backup:
            result = reversal_ai.analyze_reversal_candidates([{"symbol": "TEST"}])
        backup.assert_called_once()
        self.assertEqual(result["provider"], "OxionAI (backup)")
        self.assertEqual(result["fallback_from"], "Gemini")

    def test_replay_gemini_failure_uses_oxion_backup_when_enabled(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "get_oxion_backup_enabled", return_value=True
        ), patch.object(reversal_ai, "_complete", side_effect=RuntimeError("Gemini unavailable")), patch(
            "oxion_client.analyze_replay_reversal_candidates", return_value={"candidates": [], "model": "oxion-model"}
        ) as backup:
            result = reversal_ai.analyze_replay_reversal_candidates([{"symbol": "TEST"}], "2026-11-23T10:00:00+05:30")
        backup.assert_called_once()
        self.assertEqual(result["provider"], "OxionAI (backup)")
        self.assertEqual(result["fallback_from"], "Gemini")

    def test_gemini_failure_does_not_fallback_when_disabled(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "get_oxion_backup_enabled", return_value=False
        ), patch.object(reversal_ai, "_complete", side_effect=RuntimeError("Gemini unavailable")), patch(
            "oxion_client.analyze_reversal_candidates"
        ) as backup:
            with self.assertRaisesRegex(RuntimeError, "Gemini unavailable"):
                reversal_ai.analyze_reversal_candidates([{"symbol": "TEST"}])
        backup.assert_not_called()


    def test_ai_payload_excludes_all_strategy_outputs(self):
        cleaned = reversal_ai._price_action_payload([{
            "symbol": "TEST",
            "company": "Test Co",
            "opening_gain_pct": 4.5,
            "strategy_1_signal": "BUY",
            "strategy_2_score": 90,
            "strategy_3_signal": "BUY",
            "strategy_4_signal": "BUY",
            "strategy_results": {"s1": "BUY"},
            "candles": [{
                "timestamp": "2026-11-23T09:30:00+05:30",
                "open": 100, "high": 105, "low": 99, "close": 104, "volume": 5000,
                "strategy_signal": "BUY",
            }],
        }])
        self.assertEqual(set(cleaned[0]), {"symbol", "company", "opening_gain_pct", "candles"})
        self.assertEqual(set(cleaned[0]["candles"][0]), {"timestamp", "open", "high", "low", "close", "volume"})

    def test_live_prompt_requests_independent_bullish_pullback(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "_complete", return_value=({"candidates": []}, "gemini-2.5-flash", {})
        ) as complete:
            reversal_ai.analyze_reversal_candidates([{
                "symbol": "TEST", "candles": [{"timestamp": "2026-11-23T09:30:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 5000}],
                "strategy_3_signal": "BUY",
            }])
        messages = complete.call_args.args[1]
        self.assertIn("BUY-THE-PULLBACK", messages[0]["content"])
        self.assertIn("four strategy engines", messages[0]["content"])
        self.assertNotIn("strategy_3_signal", messages[1]["content"])

    def test_replay_prompt_is_point_in_time_and_independent(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Gemini"), patch.object(
            reversal_ai, "_complete", return_value=({"candidates": []}, "gemini-2.5-flash", {})
        ) as complete:
            reversal_ai.analyze_replay_reversal_candidates([{
                "symbol": "TEST", "candles": [{"timestamp": "2026-11-23T09:30:00+05:30", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 5000}],
                "strategy_1_signal": "BUY",
            }], "2026-11-23T09:30:00+05:30")
        messages = complete.call_args.args[1]
        self.assertIn("BUY-THE-PULLBACK", messages[0]["content"])
        self.assertIn("Never use future candles", messages[0]["content"])
        self.assertNotIn("strategy_1_signal", messages[1]["content"])


if __name__ == "__main__":
    unittest.main()
