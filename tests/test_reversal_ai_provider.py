import unittest
from unittest.mock import patch

import reversal_ai


class ReversalAIProviderTests(unittest.TestCase):
    def test_default_provider_is_gemini(self):
        with patch.object(reversal_ai, "get_app_setting", return_value=None):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "Gemini")

    def test_saved_oxionai_provider_is_used(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="OxionAI"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "OxionAI")

    def test_unknown_saved_provider_falls_back_to_gemini(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="NaraRouter"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "Gemini")


    def test_saved_nemotron_provider_is_used(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="Nemotron"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "Nemotron")

    def test_chat_routes_nemotron_to_gateway_handler(self):
        with patch.object(reversal_ai, "get_active_reversal_provider", return_value="Nemotron"), \
             patch.object(reversal_ai, "_nemotron_text_completion", return_value=("Hello from Nemotron", "nvidia/nemotron-3.5-lightning-free", {})) as completion:
            result = reversal_ai.chat_with_selected_model(
                [{"role": "user", "content": "Hello"}],
                model_name="nvidia/nemotron-3.5-lightning-free",
            )
        completion.assert_called_once()
        self.assertEqual(result["provider"], "Nemotron")
        self.assertEqual(result["model"], "nvidia/nemotron-3.5-lightning-free")
        self.assertEqual(result["answer"], "Hello from Nemotron")

    def test_generic_completion_dispatches_to_nemotron(self):
        expected = ({"candidates": []}, "nvidia/nemotron-3.5-lightning-free", {})
        with patch.object(reversal_ai, "_nemotron_completion", return_value=expected) as completion:
            self.assertEqual(reversal_ai._complete("Nemotron", [{"role": "user", "content": "test"}]), expected)
        completion.assert_called_once()

    def test_json_parser_accepts_json(self):
        self.assertEqual(reversal_ai._extract_json('{"candidates": []}'), {"candidates": []})

    def test_json_parser_accepts_markdown_fence(self):
        self.assertEqual(reversal_ai._extract_json('```json' + chr(10) + '{"candidates": []}' + chr(10) + '```'), {"candidates": []})

    def test_json_parser_rejects_invalid_output(self):
        with self.assertRaises(RuntimeError):
            reversal_ai._extract_json("not json")

    def test_backup_is_enabled_by_default(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="1"):
            self.assertTrue(reversal_ai.get_oxion_backup_enabled())

    def test_backup_can_be_disabled(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="0"):
            self.assertFalse(reversal_ai.get_oxion_backup_enabled())


if __name__ == "__main__":
    unittest.main()
