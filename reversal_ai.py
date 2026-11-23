import json
import os
import re

import requests

from database import get_app_setting

NARAROUTER_BASE_URL = "https://router.bynara.id/v1"
PROVIDER_SETTING_KEY = "reversal_ai_provider"
SUPPORTED_PROVIDERS = ("OxionAI", "NaraRouter")


def _secret(name, default=""):
    try:
        import streamlit as st
        value = st.secrets.get(name, default)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.getenv(name, default)


def get_active_reversal_provider():
    value = str(get_app_setting(PROVIDER_SETTING_KEY, "OxionAI") or "OxionAI").strip()
    return value if value in SUPPORTED_PROVIDERS else "OxionAI"


def get_nararouter_models(api_key=None):
    api_key = api_key or _secret("NARAROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("NARAROUTER_API_KEY is missing from Streamlit Secrets.")
    response = requests.get(
        f"{NARAROUTER_BASE_URL}/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"NaraRouter model-list request failed (HTTP {response.status_code}): {response.text[:500]}")
    data = response.json()
    models = data.get("data", []) if isinstance(data, dict) else []
    if not isinstance(models, list) or not models:
        raise RuntimeError("NaraRouter returned an empty model catalogue for this API key.")
    return models


def resolve_nararouter_model(api_key=None):
    configured = _secret("NARAROUTER_MODEL")
    models = get_nararouter_models(api_key)
    ids = [str(item.get("id")) for item in models if isinstance(item, dict) and item.get("id")]
    if configured:
        if configured not in ids:
            raise RuntimeError(f"Configured NARAROUTER_MODEL '{configured}' is not available to this API key.")
        return configured
    if not ids:
        raise RuntimeError("NaraRouter returned no usable model IDs.")
    return ids[0]


def _extract_json(content):
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Selected AI provider returned an empty response.")
    value = content.strip()
    if value.startswith("```"):
        value = re.sub(r"^\`\`\`(?:json)?\s*", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*\`\`\`$", "", value)
    try:
        parsed = json.loads(value)
    except ValueError:
        start, end = value.find("{"), value.rfind("}")
        if start < 0 or end <= start:
            raise RuntimeError("Selected AI provider did not return valid JSON.")
        try:
            parsed = json.loads(value[start:end + 1])
        except ValueError as exc:
            raise RuntimeError("Selected AI provider did not return valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("Selected AI provider response must be a JSON object.")
    return parsed


def _nararouter_completion(messages, timeout=55):
    api_key = _secret("NARAROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("NARAROUTER_API_KEY is missing from Streamlit Secrets.")
    model = resolve_nararouter_model(api_key)
    response = requests.post(
        f"{NARAROUTER_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": messages,
            "temperature": 0.1,
            "reasoning_effort": "medium",
        },
        timeout=timeout,
    )
    if not response.ok:
        raise RuntimeError(f"NaraRouter inference failed (HTTP {response.status_code}): {response.text[:700]}")
    body = response.json()
    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError("NaraRouter returned no completion choices.")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return _extract_json(content), body.get("model", model), body.get("usage", {})


def get_provider_models(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "NaraRouter":
        return get_nararouter_models()
    from oxion_client import get_oxion_models
    return get_oxion_models()


def resolve_provider_model(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "NaraRouter":
        return resolve_nararouter_model()
    from oxion_client import resolve_oxion_model
    return resolve_oxion_model()


def _complete(provider, messages, timeout=55):
    if provider == "NaraRouter":
        return _nararouter_completion(messages, timeout=timeout)
    from oxion_client import _completion
    return _completion(messages, timeout=timeout)


def analyze_reversal_candidates(stocks):
    from oxion_client import analyze_reversal_candidates as oxion_analysis
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_analysis(stocks)
    result, model, usage = _complete(provider, [
        {"role": "system", "content": (
            "You are an institutional-style NSE cash-equity price-action analyst. Analyze ONLY the supplied "
            "stocks, already selected by the fixed 09:15-09:30 15-minute gain filter of 3%-9%. Never add stocks. "
            "Find bullish reversal points using completed 15-minute OHLCV candles, sell-side liquidity sweeps and "
            "reclaim, failed breakdowns, support rejection, bullish displacement, market-structure shift and "
            "volume confirmation. Use only supplied evidence; never invent prices, timestamps or news. If weak, "
            "return WATCH or NO_TRADE. BUY is not a guarantee. Return strict JSON."
        )},
        {"role": "user", "content": json.dumps({
            "task": "Independently locate actionable bullish reversal points in these selected stocks.",
            "output_schema": {"candidates": [{
                "symbol": "exact supplied symbol", "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100", "reversal_type": "short label",
                "reversal_candle_time": "exact supplied timestamp",
                "evidence_candle_times": ["exact supplied timestamps"],
                "entry_price": "number or null", "stop_loss": "number or null",
                "target_1": "number or null", "target_2": "number or null",
                "rationale": "evidence-based explanation", "invalidation": "invalidation condition"
            }], "market_summary": "brief", "limitations": ["data limitations"]},
            "rules": [
                "Return one candidate per supplied symbol, including NO_TRADE.",
                "Use only timestamps in that symbol's candles.",
                "BUY requires completed-candle evidence and valid entry/stop/targets.",
                "Do not issue stale or already-missed BUY signals.",
                "Never alter the 3%-9% selection rule or add symbols.",
                "The opening gain is eligibility only, not reversal evidence."
            ],
            "stocks": stocks,
        }, ensure_ascii=False, default=str)}
    ])
    result["model"] = model
    result["usage"] = usage
    return result


def analyze_replay_reversal_candidates(stocks, replay_timestamp):
    from oxion_client import analyze_replay_reversal_candidates as oxion_replay
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_replay(stocks, replay_timestamp)
    result, model, usage = _complete(provider, [
        {"role": "system", "content": (
            "You are an institutional-style NSE cash-equity historical replay analyst. Analyze ONLY supplied "
            "preselected stocks and candles visible at replay_timestamp. This is point-in-time simulation: never "
            "use future candles, hindsight, later price action, news or external data. Find bullish reversal points "
            "using liquidity sweep/reclaim, failed breakdown, support rejection, bullish displacement, market "
            "structure shift and volume. BUY only if confirmed by each stock's latest visible completed candle. "
            "For BUY, reversal_candle_time must equal that stock's latest supplied candle timestamp. If earlier, "
            "return WATCH or NO_TRADE. Use only supplied prices/timestamps. Return strict JSON."
        )},
        {"role": "user", "content": json.dumps({
            "task": "Analyze this historical snapshot as if the market clock is exactly replay_timestamp.",
            "replay_timestamp": str(replay_timestamp),
            "output_schema": {"candidates": [{
                "symbol": "exact supplied symbol", "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100", "reversal_type": "short label",
                "reversal_candle_time": "current latest candle timestamp",
                "evidence_candle_times": ["exact supplied timestamps"],
                "entry_price": "number or null", "stop_loss": "number or null",
                "target_1": "number or null", "target_2": "number or null",
                "rationale": "evidence-based explanation", "invalidation": "what invalidates setup"
            }], "market_summary": "brief", "limitations": ["data limitations"]},
            "rules": [
                "Return exactly one candidate per supplied stock.",
                "BUY timestamp must equal that stock's latest supplied candle.",
                "Evidence timestamps must all be supplied timestamps.",
                "Never use candles after replay_timestamp.",
                "Never send a delayed BUY for an earlier reversal candle.",
                "The 09:15-09:30 3%-9% filter is eligibility only.",
                "If uncertain, return WATCH or NO_TRADE."
            ],
            "stocks": stocks,
        }, ensure_ascii=False, default=str)}
    ], timeout=55)
    result["model"] = model
    result["usage"] = usage
    return result
