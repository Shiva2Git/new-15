import unittest
from unittest.mock import Mock, patch

import reversal_ai


class NVIDIAProviderTests(unittest.TestCase):
    def test_provider_model_is_nvidia_nemotron(self):
        with patch.object(reversal_ai, "_nvidia_api_key", return_value="test-key"):
            self.assertEqual(reversal_ai.resolve_provider_model("NVIDIA"), reversal_ai.NVIDIA_DEFAULT_MODEL)

    def test_model_catalog_uses_configured_default(self):
        with patch.object(reversal_ai, "_nvidia_api_key", return_value="test-key"):
            models = reversal_ai.get_provider_models("NVIDIA")
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], reversal_ai.NVIDIA_DEFAULT_MODEL)

    def test_generic_completion_dispatches_to_nvidia_and_parses_json(self):
        with patch.object(
            reversal_ai,
            "_nvidia_completion",
            return_value=('{"candidates": []}', reversal_ai.NVIDIA_DEFAULT_MODEL, {"total_tokens": 10}),
        ) as completion:
            result = reversal_ai._complete("NVIDIA", [{"role": "user", "content": "Return JSON"}])
        completion.assert_called_once()
        self.assertEqual(result[0], {"candidates": []})
        self.assertEqual(result[1], reversal_ai.NVIDIA_DEFAULT_MODEL)
        self.assertEqual(result[2]["total_tokens"], 10)

    @patch("reversal_ai.requests.post")
    def test_nvidia_completion_sends_chat_completions_request(self, post):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "choices": [{"message": {"content": '{"candidates": []}'}}],
            "usage": {"total_tokens": 12},
        }
        post.return_value = response
        with patch.object(reversal_ai, "_nvidia_api_key", return_value="test-key"):
            content, model, usage = reversal_ai._nvidia_completion(
                [{"role": "user", "content": "test"}], stream=False
            )
        self.assertEqual(content, '{"candidates": []}')
        self.assertEqual(model, reversal_ai.NVIDIA_DEFAULT_MODEL)
        self.assertEqual(usage["total_tokens"], 12)
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/chat/completions"))
        self.assertEqual(kwargs["json"]["model"], reversal_ai.NVIDIA_DEFAULT_MODEL)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")

    def test_ai_payload_removes_company_and_strategy_outputs_but_keeps_ohlcv(self):
        cleaned = reversal_ai._price_action_payload([{
            "symbol": "TEST",
            "company": "Test Co",
            "opening_gain_pct": 4.5,
            "strategy_1_signal": "BUY",
            "candles": [{
                "timestamp": "2026-11-23T09:30:00+05:30",
                "open": 100, "high": 105, "low": 99, "close": 104, "volume": 5000,
                "strategy_signal": "BUY",
            }],
        }])
        self.assertEqual(set(cleaned[0]), {"symbol", "opening_gain_pct", "candles"})
        self.assertEqual(
            set(cleaned[0]["candles"][0]),
            {"timestamp", "open", "high", "low", "close", "volume"},
        )

    def test_live_nvidia_failure_uses_oxion_backup_when_enabled(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="NVIDIA"), patch.object(
            reversal_ai, "get_oxion_backup_enabled", return_value=True
        ), patch.object(reversal_ai, "_complete", side_effect=RuntimeError("NVIDIA unavailable")), patch(
            "oxion_client.analyze_reversal_candidates",
            return_value={"candidates": [], "model": "oxion-model"},
        ) as backup:
            result = reversal_ai.analyze_reversal_candidates([{"symbol": "TEST"}])
        backup.assert_called_once()
        self.assertEqual(result["provider"], "OxionAI (backup)")
        self.assertEqual(result["fallback_from"], "NVIDIA")

    def test_replay_nvidia_failure_uses_oxion_backup_when_enabled(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="NVIDIA"), patch.object(
            reversal_ai, "get_oxion_backup_enabled", return_value=True
        ), patch.object(reversal_ai, "_complete", side_effect=RuntimeError("NVIDIA unavailable")), patch(
            "oxion_client.analyze_replay_reversal_candidates",
            return_value={"candidates": [], "model": "oxion-model"},
        ) as backup:
            result = reversal_ai.analyze_replay_reversal_candidates(
                [{"symbol": "TEST"}], "2026-11-23T10:00:00+05:30"
            )
        backup.assert_called_once()
        self.assertEqual(result["provider"], "OxionAI (backup)")
        self.assertEqual(result["fallback_from"], "NVIDIA")


if __name__ == "__main__":
    unittest.main()
