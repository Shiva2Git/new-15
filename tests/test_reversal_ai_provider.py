import unittest
from unittest.mock import patch

import reversal_ai


class ReversalAIProviderTests(unittest.TestCase):
    def test_default_provider_is_oxionai(self):
        with patch.object(reversal_ai, "get_app_setting", return_value=None):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "OxionAI")

    def test_saved_nararouter_provider_is_used(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="NaraRouter"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "NaraRouter")

    def test_unknown_saved_provider_falls_back_to_oxionai(self):
        with patch.object(reversal_ai, "get_app_setting", return_value="Other"):
            self.assertEqual(reversal_ai.get_active_reversal_provider(), "OxionAI")

    def test_nararouter_json_parser_accepts_json(self):
        self.assertEqual(reversal_ai._extract_json('{"candidates": []}'), {"candidates": []})

    def test_nararouter_json_parser_accepts_markdown_fence(self):
        self.assertEqual(reversal_ai._extract_json('```json\\n{"candidates": []}\\n```'), {"candidates": []})

    def test_nararouter_json_parser_rejects_invalid_output(self):
        with self.assertRaises(RuntimeError):
            reversal_ai._extract_json("not json")

    def test_nararouter_model_discovery_requires_key(self):
        with patch.object(reversal_ai, "_secret", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "NARAROUTER_API_KEY"):
                reversal_ai.get_nararouter_models()

    def test_nararouter_model_must_be_available(self):
        with patch.object(reversal_ai, "_secret", return_value="test-key"), patch.object(
            reversal_ai, "get_nararouter_models", return_value=[{"id": "deepseek-3.2"}]
        ):
            with self.assertRaisesRegex(RuntimeError, "not available"):
                reversal_ai.resolve_nararouter_model()


if __name__ == "__main__":
    unittest.main()
