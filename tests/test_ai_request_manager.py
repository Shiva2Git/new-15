import threading
import time
import unittest
from unittest.mock import patch

import ai_request_manager as manager


class AIRequestManagerTests(unittest.TestCase):
    def test_requests_are_serialized_and_higher_priority_runs_first(self):
        entered = threading.Event()
        release = threading.Event()
        order = []

        def first():
            with manager.ai_request_slot("NVIDIA", priority=5):
                entered.set()
                release.wait(2)

        def queued(name, priority):
            manager.run_ai_request("NVIDIA", lambda: order.append(name), priority=priority)

        owner = threading.Thread(target=first)
        owner.start()
        self.assertTrue(entered.wait(1))
        low = threading.Thread(target=queued, args=("replay", 20))
        high = threading.Thread(target=queued, args=("live", 0))
        low.start()
        deadline = time.monotonic() + 1
        while manager.get_ai_queue_status()["NVIDIA"]["waiting"] < 1 and time.monotonic() < deadline:
            time.sleep(0.005)
        high.start()
        deadline = time.monotonic() + 1
        while manager.get_ai_queue_status()["NVIDIA"]["waiting"] < 2 and time.monotonic() < deadline:
            time.sleep(0.005)
        release.set()
        owner.join(2)
        high.join(2)
        low.join(2)
        self.assertEqual(order, ["live", "replay"])

    def test_http_402_is_not_retried(self):
        operation = unittest.mock.Mock(side_effect=RuntimeError("Provider failed (HTTP 402): quota"))
        with self.assertRaisesRegex(RuntimeError, "no retry attempted"):
            manager.run_ai_request("NVIDIA", operation)
        self.assertEqual(operation.call_count, 1)

    def test_http_429_uses_bounded_retries(self):
        operation = unittest.mock.Mock(side_effect=[
            RuntimeError("Provider failed (HTTP 429)"),
            RuntimeError("Provider failed (HTTP 429)"),
            "ok",
        ])
        with patch.object(manager.time, "sleep"):
            result = manager.run_ai_request("NVIDIA", operation)
        self.assertEqual(result, "ok")
        self.assertEqual(operation.call_count, 3)

    def test_providers_have_separate_capacity(self):
        self.assertIn("NVIDIA", manager.get_ai_queue_status())
        self.assertIn("OxionAI", manager.get_ai_queue_status())


if __name__ == "__main__":
    unittest.main()
