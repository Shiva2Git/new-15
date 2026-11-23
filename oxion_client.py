import json
import os
import requests

BASE_URL = "https://www.oxionai.com/v1"


def _secret(name, default=""):
    try:
        import streamlit as st
        value = st.secrets.get(name, default)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.getenv(name, default)


def _headers(api_key):
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def get_oxion_models(api_key=None):
    api_key = api_key or _secret("OXIONAI_API_KEY")
    if not api_key:
        raise RuntimeError("OXIONAI_API_KEY is missing from Streamlit Secrets.")
    response = requests.get(f"{BASE_URL}/models", headers=_headers(api_key), timeout=20)
    if not response.ok:
        raise RuntimeError(f"OxionAI model-list request failed (HTTP {response.status_code}): {response.text[:500]}")
    data = response.json()
    models = data.get("data", [])
    if not isinstance(models, list) or not models:
        raise RuntimeError("OxionAI returned an empty model catalogue.")
    return models


def resolve_oxion_model(api_key=None):
    api_key = api_key or _secret("OXIONAI_API_KEY")
    configured = _secret("OXIONAI_MODEL")
    models = get_oxion_models(api_key)
    by_id = {str(item.get("id")): item for item in models if item.get("id")}
    if configured and configured in by_id:
        return configured
    preferred = [
        item for item in models
        if item.get("type", "chat") == "chat"
        and "reasoning" in item.get("capabilities", [])
        and ("json_mode" in item.get("capabilities", []) or not item.get("capabilities"))
    ]
    if not preferred:
        preferred = [item for item in models if item.get("type", "chat") == "chat"]
    if not preferred:
        raise RuntimeError("OxionAI has no available chat model for reversal analysis.")
    return str(preferred[0]["id"])


def _completion(messages, temperature=0.1, timeout=55):
    api_key = _secret("OXIONAI_API_KEY")
    if not api_key:
        raise RuntimeError("OXIONAI_API_KEY is missing from Streamlit Secrets.")
    model = resolve_oxion_model(api_key)
    response = requests.post(
        f"{BASE_URL}/chat/completions",
        headers=_headers(api_key),
        json={
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        },
        timeout=timeout,
    )
    if not response.ok:
        raise RuntimeError(f"OxionAI inference failed (HTTP {response.status_code}): {response.text[:700]}")
    body = response.json()
    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError("OxionAI returned no completion choices.")
    content = choices[0].get("message", {}).get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("OxionAI returned an empty response.")
    try:
        result = json.loads(content)
    except ValueError as exc:
        raise RuntimeError("OxionAI response was not valid JSON.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("OxionAI response must be a JSON object.")
    return result, model, body.get("usage", {})


def analyze_reversal_candidates(stocks):
    system = (
        "You are an institutional-style NSE cash-equity price-action analyst. "
        "Analyze ONLY the supplied stocks, which have already passed the user's fixed "
        "09:15-09:30 15-minute candle gain filter of 3%-9%. Never add or substitute stocks. "
        "Your job is to independently locate possible bullish reversal points in the supplied "
        "completed 15-minute OHLCV candles. Do not merely wait for a Python strategy signal. "
        "Study market structure, sell-side liquidity sweeps and reclaim, failed breakdowns, "
        "support rejection, bullish displacement/engulfing, market-structure shift, volume "
        "confirmation, and whether the proposed entry is still actionable. These are analysis "
        "lenses, not mandatory checkboxes. Use only evidence in the supplied data. "
        "Do not invent indicators, news, prices, candle times, or levels. If evidence is weak, "
        "return WATCH or NO_TRADE. A BUY means a completed-candle bullish reversal is confirmed, "
        "not a prediction of guaranteed profit. Return strict JSON only."
    )
    user = {
        "task": "Find bullish reversal points among these already-selected stocks.",
        "output_schema": {
            "candidates": [{
                "symbol": "exact supplied symbol",
                "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100",
                "reversal_type": "short label",
                "reversal_candle_time": "exact supplied candle timestamp",
                "evidence_candle_times": ["exact supplied timestamps"],
                "entry_price": "number or null",
                "stop_loss": "number or null",
                "target_1": "number or null",
                "target_2": "number or null",
                "rationale": "concise evidence-based explanation",
                "invalidation": "what would invalidate the setup"
            }],
            "market_summary": "brief",
            "limitations": ["data limitations"]
        },
        "rules": [
            "Return one candidate per supplied symbol, including NO_TRADE where appropriate.",
            "Use only timestamps present in that symbol's candle list.",
            "BUY requires completed-candle evidence, an entry above stop loss, and targets above entry.",
            "Do not output a BUY if the reversal candle is old and price has already moved too far.",
            "Never change the 3%-9% selection rule or scan outside the supplied watchlist.",
            "Do not claim that the 09:15 candle gain itself is a reversal signal."
        ],
        "stocks": stocks,
    }
    result, model, usage = _completion([
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False, default=str)},
    ])
    result["model"] = model
    result["usage"] = usage
    return result


def review_local_prediction(state, strategy, signal_payload, local_prediction):
    task = {
        "task": "Review this local price-action model prediction. Do not invent missing market facts.",
        "strategy": strategy,
        "signal_evidence": signal_payload,
        "local_prediction": local_prediction,
        "instruction": "Return JSON with assessment, concerns, missing_evidence and feedback_label. "
                       "feedback_label must be positive, non_positive or uncertain. Advisory only; "
                       "do not modify strategy rules and do not treat feedback as ground truth.",
    }
    result, model, usage = _completion([
        {"role": "system", "content": "You are a careful price-action model reviewer. Return strict JSON."},
        {"role": "user", "content": json.dumps(task, ensure_ascii=False, default=str)},
    ])
    return {"enabled": True, "feedback": result, "model": model, "usage": usage}


def analyze_replay_reversal_candidates(stocks, replay_timestamp):
    system = (
        "You are an institutional-style NSE cash-equity historical replay analyst. "
        "Analyze only the supplied preselected stocks and only candles visible up to the supplied replay timestamp. "
        "This is a point-in-time simulation. Never use future candles, later price action, hindsight, news, or external data. "
        "Identify possible bullish reversal points using market structure, sell-side liquidity sweeps and reclaim, "
        "failed breakdowns, support rejection, bullish displacement, market-structure shift, and volume. "
        "Only return BUY when the reversal is confirmed by the final currently visible completed candle itself. "
        "The reversal_candle_time for BUY must equal the last supplied candle timestamp for that stock. "
        "If a reversal happened earlier, return WATCH or NO_TRADE, not a late BUY. "
        "Use only exact supplied timestamps and prices. Do not invent values. Return strict JSON."
    )
    user = {
        "task": "Analyze this historical replay snapshot as if the market clock is exactly replay_timestamp.",
        "replay_timestamp": str(replay_timestamp),
        "output_schema": {
            "candidates": [{
                "symbol": "exact supplied symbol",
                "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100",
                "reversal_type": "short label",
                "reversal_candle_time": "exact timestamp of the current last visible candle",
                "evidence_candle_times": ["exact supplied timestamps only"],
                "entry_price": "number or null",
                "stop_loss": "number or null",
                "target_1": "number or null",
                "target_2": "number or null",
                "rationale": "evidence-based explanation",
                "invalidation": "what invalidates the setup"
            }],
            "market_summary": "brief",
            "limitations": ["data limitations"]
        },
        "rules": [
            "Return exactly one candidate per supplied stock.",
            "BUY reversal_candle_time must equal that stock's latest supplied candle timestamp.",
            "All evidence timestamps must be in that stock's supplied candles.",
            "Never infer a signal from candles after replay_timestamp.",
            "Never send a delayed BUY for a reversal candle earlier than the current replay candle.",
            "Use the 09:15-09:30 3%-9% filter as an existing eligibility constraint, not as reversal evidence.",
            "If uncertain, return WATCH or NO_TRADE."
        ],
        "stocks": stocks,
    }
    result, model, usage = _completion([
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False, default=str)},
    ], timeout=55)
    result["model"] = model
    result["usage"] = usage
    return result
