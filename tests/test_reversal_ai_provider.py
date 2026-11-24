import unittest
from unittest.mock import patch

import reversal_ai


class ReversalAIProviderTests(unittest.TestCase):
    def test_default_provider_is_nvidia(self):
        with patch.object(reversal_ai, "get_app_setting", return_value=None):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "NVIDIA")

    def test_saved_oxionai_provider_is_used(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="OxionAI"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "OxionAI")

    def test_unknown_saved_provider_falls_back_to_nvidia(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="NaraRouter"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "NVIDIA")

    def test_legacy_gemini_and_nemotron_provider_names_fall_back_to_nvidia(self):
        for value in ("Gemini", "Nemotron"):
            with self.subTest(value=value), patch.object(reversal_ai, "get_app_setting", return_value=value):
                self.assertEqual(reversal_ai.get_active_reversal_provider(), "NVIDIA")

    def test_nvidia_default_model_is_configured(self):
        self.assertEqual(reversal_ai.NVIDIA_DEFAULT_MODEL, "nvidia/nemotron-3.5-lightning-30b-a3b")

    def test_supported_providers_are_current(self):
        self.assertEqual(reversal_ai.SUPPORTED_PROVIDERS, ("NVIDIA", "OxionAI"))

    def test_json_parser_accepts_json(self):
        self.assertEqual(reversal_ai._extract_json('{"candidates": []}'), {"candidates": []})

    def test_json_parser_accepts_markdown_fence(self):
        fence = chr(96) * 3
        self.assertEqual(
            reversal_ai._extract_json(fence + 'json' + chr(10) + '{"candidates": []}' + chr(10) + fence),
            {"candidates": []},
        )

    def test_json_parser_extracts_object_from_surrounding_text(self):
        self.assertEqual(reversal_ai._extract_json('Result: {"candidates": []} done'), {"candidates": []})

    def test_json_parser_rejects_invalid_output(self):
        with self.assertRaises(RuntimeError):
            reversal_ai._extract_json("not json")

    def test_backup_is_disabled_by_default(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="0"):
            self.assertFalse(reversal_ai.get_oxion_backup_enabled())

    def test_backup_can_be_enabled(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="1"):
            self.assertTrue(reversal_ai.get_oxion_backup_enabled())


if __name__ == "__main__":
    unittest.main()
