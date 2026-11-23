import json
import os
import re

import requests

from database import get_app_setting

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"
PROVIDER_SETTING_KEY = "reversal_ai_provider"
BACKUP_SETTING_KEY = "reversal_ai_oxion_backup_enabled"
SUPPORTED_PROVIDERS = ("Gemini", "OxionAI")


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
    value = str(get_app_setting(PROVIDER_SETTING_KEY, "Gemini") or "Gemini").strip()
    return value if value in SUPPORTED_PROVIDERS else "Gemini"


def get_oxion_backup_enabled():
    value = get_app_setting(BACKUP_SETTING_KEY, "1")
    return str(value).strip().lower() not in {"0", "false", "no", "off", ""}


def set_oxion_backup_enabled(enabled):
    from database import set_app_setting
    set_app_setting(BACKUP_SETTING_KEY, "1" if enabled else "0")


def get_gemini_models(api_key=None):
    api_key = api_key or _secret("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing from Streamlit Secrets.")
    response = requests.get(
        f"{GEMINI_BASE_URL}/models",
        headers={"x-goog-api-key": api_key},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Gemini model-list request failed (HTTP {response.status_code}): {response.text[:500]}")
    data = response.json()
    models = data.get("models", []) if isinstance(data, dict) else []
    available = []
    for item in models:
        if not isinstance(item, dict):
            continue
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        model_id = str(item.get("name", "")).replace("models/", "", 1)
        if model_id:
            available.append({
                "id": model_id,
                "name": item.get("displayName", model_id),
                "supportedGenerationMethods": methods,
            })
    if not available:
        raise RuntimeError("Gemini returned no models supporting generateContent for this API key.")
    return available


def resolve_gemini_model(api_key=None):
    configured = _secret("GEMINI_MODEL", GEMINI_DEFAULT_MODEL)
    models = get_gemini_models(api_key)
    ids = {str(item.get("id")) for item in models}
    if configured not in ids:
        raise RuntimeError(
            f"Configured GEMINI_MODEL '{configured}' is not available to this API key. "
            f"Available generation models: {', '.join(sorted(ids))}"
        )
    return configured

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


def _gemini_completion(messages, timeout=55):
    api_key = _secret("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing from Streamlit Secrets.")
    model = resolve_gemini_model(api_key)
    system_text = "\n\n".join(
        str(item.get("content", "")) for item in messages if item.get("role") == "system"
    )
    user_text = "\n\n".join(
        str(item.get("content", "")) for item in messages if item.get("role") != "system"
    )
    response = requests.post(
        f"{GEMINI_BASE_URL}/models/{model}:generateContent",
        params={"key": api_key},
        json={
            "systemInstruction": {"parts": [{"text": system_text}]} if system_text else None,
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "maxOutputTokens": 8192,
            },
        },
        timeout=timeout,
    )
    if not response.ok:
        raise RuntimeError(f"Gemini inference failed (HTTP {response.status_code}): {response.text[:700]}")
    body = response.json()
    candidates = body.get("candidates") or []
    if not candidates:
        prompt_feedback = body.get("promptFeedback") or {}
        raise RuntimeError(f"Gemini returned no completion candidates: {json.dumps(prompt_feedback)[:500]}")
    parts = ((candidates[0].get("content") or {}).get("parts") or [])
    content = "".join(str(part.get("text", "")) for part in parts if isinstance(part, dict))
    usage = body.get("usageMetadata", {})
    return _extract_json(content), model, usage


def get_provider_models(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "Gemini":
        return get_gemini_models()
    from oxion_client import get_oxion_models
    return get_oxion_models()


def resolve_provider_model(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "Gemini":
        return resolve_gemini_model()
    from oxion_client import resolve_oxion_model
    return resolve_oxion_model()


def _complete(provider, messages, timeout=55):
    if provider == "Gemini":
        return _gemini_completion(messages, timeout=timeout)
    from oxion_client import _completion
    return _completion(messages, timeout=timeout)

def analyze_reversal_candidates(stocks):
    from oxion_client import analyze_reversal_candidates as oxion_analysis
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_analysis(stocks)
    try:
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
    except Exception as primary_error:
        if provider != "Gemini" or not get_oxion_backup_enabled():
            raise
        result = oxion_analysis(stocks)
        result["fallback_from"] = "Gemini"
        result["fallback_reason"] = str(primary_error)[:300]
        result["provider"] = "OxionAI (backup)"
        return result
    result["model"] = model
    result["usage"] = usage
    result["provider"] = "Gemini"
    return result


def analyze_replay_reversal_candidates(stocks, replay_timestamp):
    from oxion_client import analyze_replay_reversal_candidates as oxion_replay
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_replay(stocks, replay_timestamp)
    try:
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
    except Exception as primary_error:
        if provider != "Gemini" or not get_oxion_backup_enabled():
            raise
        result = oxion_replay(stocks, replay_timestamp)
        result["fallback_from"] = "Gemini"
        result["fallback_reason"] = str(primary_error)[:300]
        result["provider"] = "OxionAI (backup)"
        return result
    result["model"] = model
    result["usage"] = usage
    result["provider"] = "Gemini"
    return result
