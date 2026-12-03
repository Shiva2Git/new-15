import json
import os
import re
import time

import requests

from database import get_app_setting
from ai_request_manager import run_ai_request

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
PROVIDER_SETTING_KEY = "reversal_ai_provider"
BACKUP_SETTING_KEY = "reversal_ai_oxion_backup_enabled"
SUPPORTED_PROVIDERS = ("NVIDIA", "OxionAI")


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
    value = str(get_app_setting(PROVIDER_SETTING_KEY, "NVIDIA") or "NVIDIA").strip()
    return value if value in SUPPORTED_PROVIDERS else "NVIDIA"


def get_nvidia_analysis_enabled():
    value = str(get_app_setting("nvidia_ai_analysis_enabled", "1") or "1").strip().lower()
    return value not in {"0", "false", "no", "off", ""}


def _nvidia_disabled_result():
    return {
        "candidates": [],
        "market_summary": "NVIDIA analysis is disabled in app settings.",
        "limitations": ["NVIDIA analysis toggle is OFF; no NVIDIA request was sent."],
        "provider": "NVIDIA (disabled)",
        "disabled": True,
    }


def _nvidia_api_key():
    key = _secret("NVIDIA_API_KEY")
    if not key:
        raise RuntimeError("NVIDIA_API_KEY is missing from Streamlit Secrets.")
    return key


def _nvidia_model():
    return NVIDIA_DEFAULT_MODEL


def _nvidia_completion(messages, model_name=None, timeout=90, stream=False, max_tokens=16384, enable_thinking=True):
    if not get_nvidia_analysis_enabled():
        raise RuntimeError("NVIDIA analysis is disabled in app settings.")
    api_key = _nvidia_api_key()
    model = str(model_name or _nvidia_model()).strip()
    if not model:
        raise RuntimeError("NVIDIA model ID is empty.")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "seed": 0,
        "stream": stream,
    }
    if "nemotron-3.5-lightning" in model.lower():
        payload["chat_template_kwargs"] = {"enable_thinking": bool(enable_thinking)}
        if enable_thinking:
            payload["reasoning_budget"] = min(4096, max(1024, int(max_tokens) // 2))
    response = requests.post(
        f"{NVIDIA_BASE_URL}/chat/completions",
        headers=headers,
        json=payload,
        timeout=timeout,
        stream=stream,
    )
    if not response.ok:
        raise RuntimeError(f"NVIDIA inference failed (HTTP {response.status_code}): {response.text[:900]}")
    finish_reason = None
    if stream:
        chunks = []
        usage = {}
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            line = raw_line.strip()
            if line.startswith("data:"):
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                choices = event.get("choices") or []
                if choices:
                    choice = choices[0]
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        chunks.append(str(delta["content"]))
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                if event.get("usage"):
                    usage = event["usage"]
        content = "".join(chunks).strip()
    else:
        body = response.json()
        choices = body.get("choices") or []
        choice = choices[0] if choices else {}
        message = choice.get("message") or {}
        content = str(message.get("content") or "").strip()
        finish_reason = choice.get("finish_reason")
        usage = body.get("usage", {})
    if not content:
        completion_details = usage.get("completion_tokens_details", {}) if isinstance(usage, dict) else {}
        reasoning_tokens = completion_details.get("reasoning_tokens")
        diagnostic = f"finish_reason={finish_reason or 'unknown'}, completion_tokens={usage.get('completion_tokens', 'unknown') if isinstance(usage, dict) else 'unknown'}"
        if reasoning_tokens is not None:
            diagnostic += f", reasoning_tokens={reasoning_tokens}"
        if finish_reason == "length":
            diagnostic += "; Nemotron used its output-token budget before producing final text"
        raise RuntimeError(f"NVIDIA returned an empty completion ({diagnostic}).")
    return content, model, usage


def get_oxion_backup_enabled():
    value = get_app_setting(BACKUP_SETTING_KEY, "0")
    return str(value).strip().lower() not in {"0", "false", "no", "off", ""}


def set_oxion_backup_enabled(enabled):
    from database import set_app_setting
    set_app_setting(BACKUP_SETTING_KEY, "1" if enabled else "0")


def _price_action_payload(stocks):
    allowed_stock_fields = ("symbol", "opening_gain_pct", "gain_mode", "analysis_timeframe")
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


def get_provider_models(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "NVIDIA":
        _nvidia_api_key()
        return [{"id": _nvidia_model(), "name": "Nemotron 3.5 Lightning", "provider": "NVIDIA API Catalog"}]
    from oxion_client import get_oxion_models
    return get_oxion_models()


def resolve_provider_model(provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "NVIDIA":
        _nvidia_api_key()
        return _nvidia_model()
    from oxion_client import resolve_oxion_model
    return resolve_oxion_model()


def _complete(provider, messages, timeout=55, priority=10):
    def operation():
        if provider == "NVIDIA":
            content, model, usage = _nvidia_completion(
                messages, timeout=timeout, max_tokens=8192, stream=False,
                enable_thinking=False
            )
            return _extract_json(content), model, usage
        from oxion_client import _completion
        return _completion(messages, timeout=timeout)
    return run_ai_request(provider, operation, priority=priority)


def chat_with_selected_model(messages, model_name=None, timeout=90):
    provider = get_active_reversal_provider()
    if provider == "NVIDIA" and not get_nvidia_analysis_enabled():
        raise RuntimeError("NVIDIA AI chat is disabled. Turn ON NVIDIA AI analysis in the sidebar to use it.")
    return run_ai_request(
        provider,
        lambda: _chat_with_selected_model_unqueued(
            messages, model_name=model_name, timeout=timeout, provider=provider
        ),
        priority=10,
    )


def _chat_with_selected_model_unqueued(messages, model_name=None, timeout=90, provider=None):
    provider = provider or get_active_reversal_provider()
    if provider == "NVIDIA":
        model = str(model_name or resolve_provider_model("NVIDIA")).strip()
        answer, model, usage = _nvidia_completion(
            messages, model_name=model, timeout=timeout, stream=True,
            max_tokens=16384
        )
        return {"answer": answer, "provider": "NVIDIA", "model": model, "usage": usage}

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
    if provider == "NVIDIA" and not get_nvidia_analysis_enabled():
        return _nvidia_disabled_result()
    if provider == "OxionAI":
        return run_ai_request(provider, lambda: oxion_analysis(stocks), priority=0)
    try:
        result, model, usage = _complete(provider, [
            {"role": "system", "content": (
                "You are an independent NSE cash-equity price-action analyst. Your task is to find a "
                "BULLISH BUY-THE-PULLBACK setup (a pullback within or after a developing bullish move), "
                "not to run, imitate, combine, score, or learn from any of the user's four existing strategies. "
                "Those four strategy engines are completely separate; their signals, names, scores, rules, "
                "and outcomes are not inputs and must never influence your analysis. Analyze only the raw "
                "stock details and completed OHLCV candles supplied here. The stocks have already passed the "
                "configured 09:15 opening-candle timeframe and gain-range selection filter; that filter is eligibility only, never "
                "proof of a bullish setup. Use each stock's analysis_timeframe field to understand which opening candle was used for eligibility; it does not replace the independent 1H → 15M → 5M reversal context. Work like a professional institutional trader with top-down 1H → 15M → 5M analysis: 1H sets primary trend and major swing levels; 15M identifies reversal structure, liquidity sweep, market-structure shift and pullback zone; 5M confirms the precise completed-candle entry trigger, rejection/displacement and invalidation. The timeframes are separate actual feeds; never synthesize one from another. If a timeframe is missing or contradictory, return WATCH or NO_TRADE. Independently assess: (1) whether price has established bullish "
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
                    "Never alter the configured opening-candle gain filter or add symbols.",
                    "The opening gain is eligibility only, not reversal evidence. Analyse 1H trend → 15M reversal/pullback → 5M trigger; do not issue BUY unless the three timeframes align and the latest completed 5M candle confirms. Do not use or infer any of the four local strategy outputs."
                ],
                "stocks": stocks,
            }, ensure_ascii=False, default=str)}
        ], priority=0)
    except Exception as primary_error:
        if provider != "NVIDIA" or not get_oxion_backup_enabled():
            raise
        result = run_ai_request("OxionAI", lambda: oxion_analysis(stocks), priority=0)
        result["fallback_from"] = "NVIDIA"
        result["fallback_reason"] = str(primary_error)[:300]
        result["provider"] = "OxionAI (backup)"
        return result
    result["model"] = model
    result["usage"] = usage
    result["provider"] = provider
    return result


def analyze_replay_reversal_candidates(stocks, replay_timestamp):
    stocks = _price_action_payload(stocks)
    from oxion_client import analyze_replay_reversal_candidates as oxion_replay
    provider = get_active_reversal_provider()
    if provider == "NVIDIA" and not get_nvidia_analysis_enabled():
        return _nvidia_disabled_result()
    if provider == "OxionAI":
        return run_ai_request(provider, lambda: oxion_replay(stocks, replay_timestamp), priority=20)
    try:
        result, model, usage = _complete(provider, [
            {"role": "system", "content": (
                "You are a professional institutional NSE cash-equity price-action trader in a strict historical replay. "
                "Find a BULLISH BUY-THE-PULLBACK setup from raw supplied OHLCV candles only. Do not run, "
                "imitate, combine, score, or learn from the user's four existing strategy engines; their signals, "
                "names, rules, scores, and outcomes are completely separate and are not inputs. Analyze only "
                "the supplied stocks and separate genuine 1H, 15M and 5M candles visible at replay_timestamp. Use 1H for primary trend and major structure, 15M for reversal/pullback context, and 5M for the precise current trigger. Never synthesize missing timeframe data; if any timeframe is missing or contradictory, return WATCH or NO_TRADE. Never use future candles, hindsight, "
                "later price action, external data, or later news. Use each stock's analysis_timeframe field to identify its opening-candle eligibility interval. Each stock's configured opening timeframe and gain filter are eligibility "
                "only, not bullish evidence. Use the genuine 1H feed for trend, 15M for reversal/pullback, and the latest completed 5M candle for entry trigger. Never synthesize missing timeframe data. Independently assess bullish structure (higher highs/higher lows "
                "or bullish impulse/breakout), a controlled retracement toward a visible prior breakout/swing/"
                "demand/base/support area, whether that area holds, whether selling pressure weakens, and "
                "whether the latest visible completed 5M candle confirms a bullish reclaim, rejection, displacement, "
                "or break of the pullback's minor lower high. Also assess, when objectively visible, a sell-side "
                "liquidity sweep and reclaim, failed breakdown/liquidity trap, bullish CHoCH or market-structure "
                "shift, displacement/FVG, a clear order-block/breaker or demand-zone reaction, and volume "
                "expansion/absorption only when supported by supplied volume. These are optional analytical lenses, "
                "not mandatory checkboxes; choose the strongest confluence actually evidenced and state what is "
                "missing. Do not label a falling knife as a pullback or chase an extended move. Use only supplied "
                "OHLCV/volume; do not invent VWAP, EMA, RSI, order flow, "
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
                    "The configured 09:15 opening-candle timeframe and gain-range filter is eligibility only.",
                    "If trend, pullback, support hold, or current trigger is missing, return WATCH or NO_TRADE. Do not use or infer any of the four local strategy outputs."
                ],
                "stocks": stocks,
            }, ensure_ascii=False, default=str)}
        ], timeout=55, priority=20)
    except Exception as primary_error:
        if provider != "NVIDIA" or not get_oxion_backup_enabled():
            raise
        result = run_ai_request("OxionAI", lambda: oxion_replay(stocks, replay_timestamp), priority=20)
        result["fallback_from"] = "NVIDIA"
        result["fallback_reason"] = str(primary_error)[:300]
        result["provider"] = "OxionAI (backup)"
        return result
    result["model"] = model
    result["usage"] = usage
    result["provider"] = provider
    return result
