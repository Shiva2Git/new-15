import heapq
import itertools
import re
import threading
import time
from contextlib import contextmanager

_CONDITION = threading.Condition()
_WAITING = {"NVIDIA": [], "OxionAI": []}
_ACTIVE = {"NVIDIA": False, "OxionAI": False}
_SEQUENCE = itertools.count()


@contextmanager
def ai_request_slot(provider, priority=10, timeout=None):
    provider = str(provider or "NVIDIA").strip()
    if provider not in _WAITING:
        provider = "NVIDIA"
    ticket = (int(priority), next(_SEQUENCE), threading.get_ident())
    started = time.monotonic()
    with _CONDITION:
        heapq.heappush(_WAITING[provider], ticket)
        while _ACTIVE[provider] or _WAITING[provider][0] != ticket:
            remaining = None if timeout is None else timeout - (time.monotonic() - started)
            if remaining is not None and remaining <= 0:
                _WAITING[provider].remove(ticket)
                heapq.heapify(_WAITING[provider])
                _CONDITION.notify_all()
                raise TimeoutError(f"Timed out waiting for the {provider} AI request queue.")
            _CONDITION.wait(remaining)
        heapq.heappop(_WAITING[provider])
        _ACTIVE[provider] = True
    try:
        yield
    finally:
        with _CONDITION:
            _ACTIVE[provider] = False
            _CONDITION.notify_all()


def run_ai_request(provider, operation, priority=10, timeout=None, max_retries=3):
    for attempt in range(max_retries + 1):
        try:
            with ai_request_slot(provider, priority=priority, timeout=timeout):
                return operation()
        except Exception as exc:
            message = str(exc)
            if re.search(r"HTTP\\s*402", message, re.IGNORECASE):
                raise RuntimeError(f"AI provider quota/billing limit reached; no retry attempted. {message}") from exc
            retryable = re.search(r"HTTP\\s*(429|502|503|504)", message, re.IGNORECASE)
            if not retryable or attempt >= max_retries:
                raise
            time.sleep(min(2 ** attempt, 8))


def get_ai_queue_status():
    with _CONDITION:
        return {
            provider: {
                "active": _ACTIVE[provider],
                "waiting": len(_WAITING[provider]),
            }
            for provider in _WAITING
        }
