import json
import os
import re
import time

import requests

from database import get_app_setting

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_DEFAULT_MODEL = "gemini-3.1-pro"
GEMINI_FREE_MODEL_PREFERENCE = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3-flash",
    "gemini-2.5-flash-lite",
)
PROVIDER_SETTING_KEY = "reversal_ai_provider"
BACKUP_SETTING_KEY = "reversal_ai_oxion_backup_enabled"
SUPPORTED_PROVIDERS = ("Gemini", "OxionAI", "Nemotron")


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


NEMOTRON_DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-free"


def _nemotron_model():
    return str(_secret("NEMOTRON_MODEL", NEMOTRON_DEFAULT_MODEL) or NEMOTRON_DEFAULT_MODEL).strip()


def _nemotron_api_key():
    key = _secret("AI_GATEWAY_API_KEY")
    if not key:
        raise RuntimeError("AI_GATEWAY_API_KEY is missing from Streamlit Secrets. Create a Vercel AI Gateway API key and add it as a root-level secret.")
    return key


def _nemotron_text_completion(messages, model_name=None, timeout=55):
    import asyncio

    api_key = _nemotron_api_key()
    model_id = str(model_name or _nemotron_model()).strip()
    if not model_id:
        raise RuntimeError("NEMOTRON_MODEL is empty.")
    os.environ["AI_GATEWAY_API_KEY"] = api_key
    try:
        import ai
    except ImportError as exc:
        raise RuntimeError("The Vercel AI SDK for Python is not installed. Add ai>=0.10.1 to requirements.txt and redeploy.") from exc

    system_text = "\n\n".join(
        str(item.get("content", "")) for item in messages if item.get("role") == "system"
    )
    user_text = "\n\n".join(
        str(item.get("content", "")) for item in messages if item.get("role") != "system"
    )

    async def collect_stream():
        model = ai.get_model(model_id)
        sdk_messages = []
        if system_text:
            sdk_messages.append(ai.system_message(system_text))
        sdk_messages.append(ai.user_message(user_text))
        chunks = []
        async with ai.stream(model, sdk_messages) as stream:
            async for event in stream:
                if isinstance(event, ai.events.TextDelta):
                    chunks.append(event.chunk)
        return "".join(chunks)

    answer = asyncio.run(collect_stream())
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("Nemotron returned an empty streamed response.")
    return answer.strip(), model_id, {}


def _nemotron_completion(messages, timeout=55):
    content, model, usage = _nemotron_text_completion(messages, timeout=timeout)
    return _extract_json(content), model, usage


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
    configured = str(_secret("GEMINI_MODEL", GEMINI_DEFAULT_MODEL) or GEMINI_DEFAULT_MODEL).strip()
    models = get_gemini_models(api_key)
    ids = {str(item.get("id")) for item in models}
    if configured not in ids:
        raise RuntimeError(
            f"Configured Gemini model '{configured}' is not available to this API key. "
            "No automatic model substitution was made. Check the exact model ID and API access. "
            f"Available generateContent models: {', '.join(sorted(ids))}"
        )
    return configured


def _price_action_payload(stocks):
    allowed_stock_fields = ("symbol", "company", "opening_gain_pct", "gain_mode")
    allowed_candle_fields = ("timestamp", "open", "high", "low", "close", "volume")
    cleaned = []
    for stock in stocks or []:
        if not isinstance(stock, dict):
            continue
        item = {key: stock[key] for key in allowed_stock_fields if key in stock}
        timeframes = stock.get("timeframes")
        if isinstance(timeframes, dict):
            item["timeframes"] = {}
            for timeframe in ("1h", "15m", "5m"):
                rows = timeframes.get(timeframe) or []
                item["timeframes"][timeframe] = [
                    {key: candle[key] for key in allowed_candle_fields if key in candle}
                    for candle in rows if isinstance(candle, dict)
                ]
        else:
            item["candles"] = [
                {key: candle[key] for key in allowed_candle_fields if key in candle}
                for candle in (stock.get("candles") or [])
                if isinstance(candle, dict)
            ]
        cleaned.append(item)
    return cleaned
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
    request_payload = {
        "systemInstruction": {"parts": [{"text": system_text}]} if system_text else None,
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "maxOutputTokens": 8192,
        },
    }
    response = None
    retryable_statuses = {429, 500, 502, 503, 504}
    for attempt in range(3):
        try:
            response = requests.post(
                f"{GEMINI_BASE_URL}/models/{model}:generateContent",
                params={"key": api_key},
                json=request_payload,
                timeout=timeout,
            )
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
            continue
        if response.ok or response.status_code not in retryable_statuses or attempt == 2:
            break
        time.sleep(2 ** attempt)
    if response is None:
        raise RuntimeError("Gemini inference failed without receiving a response.")
    if not response.ok:
        raise RuntimeError(f"Gemini inference failed (HTTP {response.status_code}) after retries: {response.text[:700]}")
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
    if provider == "Nemotron":
        answer, model, _ = _nemotron_text_completion([
            {"role": "user", "content": "Reply with exactly CONNECTED."}
        ])
        if "CONNECTED" not in answer.upper():
            raise RuntimeError("Nemotron responded, but the connection test did not return the expected confirmation.")
        return [{"id": model, "name": "NVIDIA Nemotron 3.5 Lightning Free", "provider": "Vercel AI Gateway"}]
    from oxion_client import get_oxion_models
    return get_oxion_models()


def resolve_provider_model(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "Gemini":
        return resolve_gemini_model()
    if provider == "Nemotron":
        answer, model, _ = _nemotron_text_completion([
            {"role": "user", "content": "Reply with exactly CONNECTED."}
        ])
        if "CONNECTED" not in answer.upper():
            raise RuntimeError("Nemotron responded, but the connection test did not return the expected confirmation.")
        return [{"id": model, "name": "NVIDIA Nemotron 3.5 Lightning Free", "provider": "Vercel AI Gateway"}]
    return resolve_oxion_model()


def _complete(provider, messages, timeout=55):
    if provider == "Gemini":
        return _gemini_completion(messages, timeout=timeout)
    if provider == "Nemotron":
        return _nemotron_completion(messages, timeout=timeout)
    from oxion_client import _completion
    return _completion(messages, timeout=timeout)


def chat_with_selected_model(messages, model_name=None, timeout=90):
    provider = get_active_reversal_provider()
    if provider == "Gemini":
        api_key = _secret("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is missing from Streamlit Secrets.")
        model = str(model_name or resolve_gemini_model(api_key)).strip()
        if not model:
            raise RuntimeError("Enter a Gemini model name.")
        system_text = "\n\n".join(
            str(item.get("content", "")) for item in messages if item.get("role") == "system"
        )
        contents = [
            {
                "role": "user" if item.get("role") == "user" else "model",
                "parts": [{"text": str(item.get("content", ""))}],
            }
            for item in messages if item.get("role") != "system"
        ]
        payload = {
            "contents": contents,
            "generationConfig": {"temperature": 0.5, "maxOutputTokens": 8192},
        }
        if system_text:
            payload["systemInstruction"] = {"parts": [{"text": system_text}]}
        response = requests.post(
            f"{GEMINI_BASE_URL}/models/{model}:generateContent",
            params={"key": api_key},
            json=payload,
            timeout=timeout,
        )
        if not response.ok:
            raise RuntimeError(f"Gemini chat failed (HTTP {response.status_code}): {response.text[:700]}")
        body = response.json()
        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini chat returned no response candidates.")
        parts = ((candidates[0].get("content") or {}).get("parts") or [])
        answer = "".join(str(part.get("text", "")) for part in parts if isinstance(part, dict)).strip()
        if not answer:
            raise RuntimeError("Gemini chat returned an empty response.")
        return {"answer": answer, "provider": "Gemini", "model": model, "usage": body.get("usageMetadata", {})}

    if provider == "Nemotron":
        model = str(model_name or resolve_provider_model("Nemotron")).strip()
        answer, model, usage = _nemotron_text_completion(messages, model_name=model, timeout=timeout)
        return {"answer": answer, "provider": "Nemotron", "model": model, "usage": usage}

    from oxion_client import _headers, _secret as oxion_secret, resolve_oxion_model, BASE_URL
    api_key = oxion_secret("OXIONAI_API_KEY")
    if not api_key:
        raise RuntimeError("OXIONAI_API_KEY is missing from Streamlit Secrets.")
    model = str(model_name or resolve_oxion_model(api_key)).strip()
    if not model:
        raise RuntimeError("Enter an OxionAI model name.")
    response = requests.post(
        f"{BASE_URL}/chat/completions",
        headers=_headers(api_key),
        json={"model": model, "messages": messages, "temperature": 0.5},
        timeout=timeout,
    )
    if not response.ok:
        raise RuntimeError(f"OxionAI chat failed (HTTP {response.status_code}): {response.text[:700]}")
    body = response.json()
    choices = body.get("choices") or []
    answer = str((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    if not answer:
        raise RuntimeError("OxionAI chat returned an empty response.")
    return {"answer": answer, "provider": "OxionAI", "model": model, "usage": body.get("usage", {})}


def analyze_reversal_candidates(stocks):
    stocks = _price_action_payload(stocks)
    from oxion_client import analyze_reversal_candidates as oxion_analysis
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_analysis(stocks)
    try:
        result, model, usage = _complete(provider, [
            {"role": "system", "content": (
                "You are an independent NSE cash-equity price-action analyst. Your task is to find a "
                "BULLISH BUY-THE-PULLBACK setup (a pullback within or after a developing bullish move), "
                "not to run, imitate, combine, score, or learn from any of the user's four existing strategies. "
                "Those four strategy engines are completely separate; their signals, names, scores, rules, "
                "and outcomes are not inputs and must never influence your analysis. Analyze only the raw "
                "stock details and completed OHLCV candles supplied here. The stocks have already passed the "
                "fixed 09:15-09:30 15-minute 3%-9% selection filter; that filter is eligibility only, never "
                "proof of a bullish setup. Work like a professional institutional trader with top-down 1H → 15M → 5M analysis: 1H sets primary trend and major swing levels; 15M identifies reversal structure, liquidity sweep, market-structure shift and pullback zone; 5M confirms the precise completed-candle entry trigger, rejection/displacement and invalidation. The timeframes are separate actual feeds; never synthesize one from another. If a timeframe is missing or contradictory, return WATCH or NO_TRADE. Independently assess: (1) whether price has established bullish "
                "structure such as higher highs/higher lows or a clear bullish impulse/breakout; (2) whether "
                "price is now making a controlled corrective pullback toward a visible prior breakout level, "
                "swing level, demand/base area, or support formed by the supplied candles; (3) whether the "
                "pullback is holding that area rather than breaking down; (4) whether selling pressure appears "
                "to be weakening relative to the impulse, using only supplied OHLCV/volume; and (5) whether "
                "the latest completed 5M candle gives a clear bullish trigger such as rejection and reclaim, "
                "bullish engulfing/displacement, or break of the pullback's minor lower high. These are "
                "price-action lenses, not mandatory checkboxes. Do not call a falling knife a pullback. "
                "Do not invent VWAP, EMA, RSI, order flow, news, prices, levels, or timestamps that were not "
                "provided or cannot be derived from the candles. Do not chase an extended move. If bullish "
                "structure, a meaningful pullback, support hold, or current trigger is missing, return WATCH "
                "or NO_TRADE. For BUY, give an actionable entry near/above the current trigger, stop below "
                "the pullback invalidation low, and realistic targets based on visible structure. Return strict JSON."
            )},
            {"role": "user", "content": json.dumps({
                "task": "Independently find actionable bullish buy-the-pullback setups in these selected stocks. Ignore all four separate strategy engines.",
                "output_schema": {"candidates": [{
                    "symbol": "exact supplied symbol", "decision": "BUY | WATCH | NO_TRADE",
                    "confidence": "integer 0-100", "reversal_type": "short label describing bullish pullback/reclaim",
                    "trend_structure": "observed bullish structure or insufficient",
                    "pullback_zone": "visible price zone and candle evidence",
                    "trigger_evidence": "latest completed candle trigger",
                    "reversal_candle_time": "exact timestamp of latest completed 5M trigger candle",
                    "evidence_candle_times": ["exact supplied timestamps"],
                    "entry_price": "number or null", "stop_loss": "number or null",
                    "target_1": "number or null", "target_2": "number or null",
                    "rationale": "evidence-based explanation", "invalidation": "invalidation condition"
                }], "market_summary": "brief", "limitations": ["data limitations"]},
                "rules": [
                    "Return one candidate per supplied symbol, including NO_TRADE.",
                    "Use only supplied timestamps in the timeframe arrays. The reversal_candle_time must equal the latest completed 5M candle timestamp; evidence_candle_times must be exact timestamps from supplied 5M candles.",
                    "BUY requires bullish structure, a controlled pullback, a held support area, a current completed-candle bullish trigger, and valid entry/stop/targets.",
                    "Do not issue stale or already-missed BUY signals.",
                    "Never alter the 3%-9% selection rule or add symbols.",
                    "The opening gain is eligibility only, not reversal evidence. Analyse 1H trend → 15M reversal/pullback → 5M trigger; do not issue BUY unless the three timeframes align and the latest completed 5M candle confirms. Do not use or infer any of the four local strategy outputs."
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
    stocks = _price_action_payload(stocks)
    from oxion_client import analyze_replay_reversal_candidates as oxion_replay
    provider = get_active_reversal_provider()
    if provider == "OxionAI":
        return oxion_replay(stocks, replay_timestamp)
    try:
        result, model, usage = _complete(provider, [
            {"role": "system", "content": (
                "You are a professional institutional NSE cash-equity price-action trader in a strict historical replay. "
                "Find a BULLISH BUY-THE-PULLBACK setup from raw supplied OHLCV candles only. Do not run, "
                "imitate, combine, score, or learn from the user's four existing strategy engines; their signals, "
                "names, rules, scores, and outcomes are completely separate and are not inputs. Analyze only "
                "the supplied stocks and separate genuine 1H, 15M and 5M candles visible at replay_timestamp. Use 1H for primary trend and major structure, 15M for reversal/pullback context, and 5M for the precise current trigger. Never synthesize missing timeframe data; if any timeframe is missing or contradictory, return WATCH or NO_TRADE. Never use future candles, hindsight, "
                "later price action, external data, or later news. The 09:15-09:30 3%-9% filter is eligibility "
                "only, not bullish evidence. Use the genuine 1H feed for trend, 15M for reversal/pullback, and the latest completed 5M candle for entry trigger. Never synthesize missing timeframe data. Independently assess bullish structure (higher highs/higher lows "
                "or bullish impulse/breakout), a controlled retracement toward a visible prior breakout/swing/"
                "demand/base/support area, whether that area holds, whether selling pressure weakens, and "
                "whether the latest visible completed 5M candle confirms a bullish reclaim, rejection, displacement, "
                "or break of the pullback's minor lower high. Do not label a falling knife as a pullback or "
                "chase an extended move. Use only supplied OHLCV/volume; do not invent VWAP, EMA, RSI, order flow, "
                "prices, levels, or timestamps. BUY only when the latest visible completed candle confirms an "
                "actionable trigger now. For BUY, reversal_candle_time must equal that stock's latest supplied "
                "candle timestamp. Place the stop below the pullback invalidation low and targets at visible "
                "structure. If trend, pullback, support hold, or trigger is missing, return WATCH or NO_TRADE. "
                "Return strict JSON."
            )},
            {"role": "user", "content": json.dumps({
                "task": "Find an actionable bullish buy-the-pullback setup as if the market clock is exactly replay_timestamp. Ignore all four separate strategy engines.",
                "replay_timestamp": str(replay_timestamp),
                "output_schema": {"candidates": [{
                    "symbol": "exact supplied symbol", "decision": "BUY | WATCH | NO_TRADE",
                    "confidence": "integer 0-100", "reversal_type": "short label describing bullish pullback/reclaim",
                    "trend_structure": "observed bullish structure or insufficient",
                    "pullback_zone": "visible price zone and candle evidence",
                    "trigger_evidence": "latest visible completed candle trigger",
                    "reversal_candle_time": "exact timestamp of latest completed 5M trigger candle",
                    "evidence_candle_times": ["exact supplied timestamps"],
                    "entry_price": "number or null", "stop_loss": "number or null",
                    "target_1": "number or null", "target_2": "number or null",
                    "rationale": "evidence-based explanation", "invalidation": "what invalidates setup"
                }], "market_summary": "brief", "limitations": ["data limitations"]},
                "rules": [
                    "Return exactly one candidate per supplied stock.",
                    "BUY reversal_candle_time must equal that stock's latest completed 5M candle timestamp.",
                    "Evidence timestamps must be exact timestamps from the supplied completed 5M candle array.",
                    "Never use candles after replay_timestamp.",
                    "Never send a delayed BUY for an earlier reversal candle.",
                    "The 09:15-09:30 3%-9% filter is eligibility only.",
                    "If trend, pullback, support hold, or current trigger is missing, return WATCH or NO_TRADE. Do not use or infer any of the four local strategy outputs."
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
