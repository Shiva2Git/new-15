import unittest
from unittest.mock import Mock, patch

import reversal_ai


class GeminiProviderTests(unittest.TestCase):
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

    def test_configured_model_must_be_available(self):
        with patch.object(reversal_ai, "_secret", side_effect=lambda name, default="": "gemini-missing" if name == "GEMINI_MODEL" else "test-key"), patch.object(
            reversal_ai, "get_gemini_models", return_value=[{"id": "gemini-2.5-flash"}]
        ):
            with self.assertRaisesRegex(RuntimeError, "not available"):
                reversal_ai.resolve_gemini_model()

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


if __name__ == "__main__":
    unittest.main()
