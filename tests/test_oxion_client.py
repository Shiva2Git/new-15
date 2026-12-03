import os
import unittest
from unittest.mock import Mock, patch

from oxion_client import resolve_oxion_model


class OxionModelDiscoveryTests(unittest.TestCase):
    @patch("oxion_client.requests.get")
    def test_discovers_real_reasoning_json_model(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "data": [
                {"id": "fast-chat", "type": "chat", "capabilities": ["json_mode"]},
                {"id": "reasoning-chat", "type": "chat", "capabilities": ["reasoning", "json_mode"]},
            ]
        }
        get.return_value = response
        with patch.dict(os.environ, {"OXIONAI_API_KEY": "test-key"}, clear=False):
            os.environ.pop("OXIONAI_MODEL", None)
            self.assertEqual(resolve_oxion_model(), "reasoning-chat")
        get.assert_called_once_with(
            "https://www.oxionai.com/v1/models",
            headers={"Authorization": "Bearer test-key", "Content-Type": "application/json"},
            timeout=20,
        )

    @patch("oxion_client.requests.get")
    def test_configured_model_must_exist_in_catalogue(self, get):
        response = Mock()
        response.ok = True
        response.json.return_value = {
            "data": [{"id": "available-model", "type": "chat", "capabilities": ["json_mode"]}]
        }
        get.return_value = response
        with patch.dict(os.environ, {"OXIONAI_API_KEY": "test-key", "OXIONAI_MODEL": "missing-model"}, clear=False):
            self.assertEqual(resolve_oxion_model(), "available-model")

    @patch("oxion_client.requests.get")
    def test_http_error_is_reported(self, get):
        response = Mock()
        response.ok = False
        response.status_code = 401
        response.text = "invalid key"
        get.return_value = response
        with patch.dict(os.environ, {"OXIONAI_API_KEY": "bad-key"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                resolve_oxion_model()


if __name__ == "__main__":
    unittest.main()
