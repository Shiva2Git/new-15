import json
import os
import requests

from ai_request_manager import run_ai_request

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


def _price_action_payload(stocks):
    allowed_stock_fields = ("symbol", "company", "opening_gain_pct", "gain_mode", "analysis_timeframe")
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
    stocks = _price_action_payload(stocks)
    system = (
        "You are a professional institutional NSE cash-equity price-action trader. Find a BULLISH BUY-THE-PULLBACK "
        "setup from raw supplied OHLCV candles only. Do not run, imitate, combine, score, or learn from "
        "the user's four existing strategy engines; their signals, names, rules, scores, and outcomes "
        "are completely separate and are not inputs. Use genuine separate 1H, 15M and 5M feeds in a top-down process: 1H for primary trend and major swing structure, 15M for bullish reversal/liquidity sweep/market-structure shift/pullback zone, and 5M for the latest completed entry trigger, rejection/displacement and invalidation. Never synthesize missing timeframe data. The reversal_candle_time must equal the latest completed 5M timestamp and evidence_candle_times must be timestamps from the supplied 5M array. The supplied stocks have already passed the fixed "
        "configured 09:15 opening-candle timeframe and gain-range filter; this is eligibility only, never bullish evidence. Use the stock's analysis_timeframe field for eligibility, while independently "
        "assess bullish structure (higher highs/higher lows or a clear bullish impulse/breakout), a controlled "
        "retracement toward a visible prior breakout/swing/demand/base/support area, whether that area holds, "
        "whether selling pressure weakens using only supplied OHLCV/volume, and whether the latest completed "
        "candle confirms a bullish reclaim, rejection, displacement/engulfing, or break of the pullback's "
        "minor lower high. These are analytical lenses, not mandatory checkboxes. Do not call a falling knife "
        "a pullback or chase an extended move. Do not invent VWAP, EMA, RSI, order flow, news, prices, levels, "
        "or timestamps. BUY only when the latest completed 5M candle gives a clear actionable trigger; place the "
        "stop below the pullback invalidation low and targets at visible structure. If trend, pullback, support "
        "hold, or trigger is missing, return WATCH or NO_TRADE. Return strict JSON only."
    )
    user = {
        "task": "Independently find bullish buy-the-pullback setups among the supplied selected stocks. Ignore the four separate strategy engines.",
        "output_schema": {
            "candidates": [{
                "symbol": "exact supplied symbol",
                "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100",
                "reversal_type": "short label describing bullish pullback/reclaim",
                "trend_structure": "observed bullish structure or insufficient",
                "pullback_zone": "visible price zone and candle evidence",
                "trigger_evidence": "latest completed candle trigger",
                "reversal_candle_time": "exact timestamp of latest completed 5M trigger candle",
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
            "Use only timestamps in the supplied timeframe arrays; reversal_candle_time and evidence_candle_times must reference supplied completed 5M candles.",
            "BUY requires bullish structure, a controlled pullback, a held support area, a current completed-candle bullish trigger, and valid entry/stop/targets.",
            "Do not output a BUY if the reversal candle is old and price has already moved too far.",
            "Never change the configured opening-candle gain filter or scan outside the supplied watchlist.",
            "The opening gain is eligibility only, not bullish reversal evidence.",
            "Do not use or infer any output, condition, score, or label from the four existing strategies."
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
    result, model, usage = run_ai_request("OxionAI", lambda: _completion([
        {"role": "system", "content": "You are a careful price-action model reviewer. Return strict JSON."},
        {"role": "user", "content": json.dumps(task, ensure_ascii=False, default=str)},
    ]), priority=10)
    return {"enabled": True, "feedback": result, "model": model, "usage": usage}


def analyze_replay_reversal_candidates(stocks, replay_timestamp):
    stocks = _price_action_payload(stocks)
    system = (
        "You are a professional institutional NSE cash-equity price-action trader in a strict historical replay. Find "
        "a BULLISH BUY-THE-PULLBACK setup from raw supplied OHLCV candles only. Do not run, imitate, combine, "
        "score, or learn from the user's four existing strategy engines; their signals, names, rules, scores, "
        "and outcomes are not inputs. Analyze only the supplied stocks and separate genuine 1H, 15M and 5M candles visible up to replay_timestamp. Use 1H for primary trend/major structure, 15M for reversal and pullback context, and 5M for the precise current trigger. Never synthesize a missing timeframe; if any timeframe is missing or contradictory, return WATCH or NO_TRADE. "
        "Never use future candles, hindsight, later price action, news, or external data. The configured opening-candle timeframe and gain filter "
        "filter is eligibility only, not bullish evidence. Use the genuine 1H feed for trend, 15M for reversal/pullback, and the latest completed 5M candle for entry trigger. Never synthesize missing timeframe data. Independently assess bullish structure (higher highs/"
        "higher lows or bullish impulse/breakout), a controlled retracement toward visible prior breakout/swing/"
        "demand/base/support, whether that area holds, whether selling pressure weakens, and whether the latest "
        "visible completed candle confirms a bullish reclaim, rejection, displacement/engulfing, or break of the "
        "pullback's minor lower high. Also consider, when objectively visible, sell-side liquidity sweep/reclaim, "
        "failed breakdown/liquidity trap, bullish CHoCH or market-structure shift, displacement/FVG, a clear "
        "order-block/breaker or demand-zone reaction, and volume expansion/absorption supported by supplied volume. "
        "These are optional analytical lenses, not mandatory checkboxes; choose only the strongest evidence actually "
        "present and state what is missing. Do not call a falling knife a pullback or chase an extended move. Use only "
        "supplied OHLCV/volume; do not invent indicators, news, prices, levels, or timestamps. BUY only when the "
        "latest visible completed 5M candle confirms an actionable trigger now. BUY reversal_candle_time must equal "
        "that stock's latest completed 5M candle timestamp. Place stop below pullback invalidation and targets at "
        "visible structure. If trend, pullback, support hold, or trigger is missing, return WATCH or NO_TRADE. "
        "Return strict JSON."
    )
    user = {
        "task": "Find an actionable bullish buy-the-pullback setup as if the market clock is exactly replay_timestamp. Ignore all four separate strategy engines.",
        "replay_timestamp": str(replay_timestamp),
        "output_schema": {
            "candidates": [{
                "symbol": "exact supplied symbol",
                "decision": "BUY | WATCH | NO_TRADE",
                "confidence": "integer 0-100",
                "reversal_type": "short label describing bullish pullback/reclaim",
                "trend_structure": "observed bullish structure or insufficient",
                "pullback_zone": "visible price zone and candle evidence",
                "trigger_evidence": "latest visible completed candle trigger",
                "reversal_candle_time": "exact timestamp of latest completed 5M trigger candle",
                "evidence_candle_times": ["exact supplied completed 5M timestamps only"],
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
            "BUY reversal_candle_time must equal that stock's latest completed 5M candle timestamp.",
            "All evidence timestamps must be exact timestamps from that stock's supplied completed 5M candles.",
            "Never infer a signal from candles after replay_timestamp.",
            "Never send a delayed BUY for a reversal candle earlier than the current replay candle.",
            "BUY requires bullish structure, a controlled pullback, a held support area, a current completed-candle trigger, and valid risk levels.",
            "Use each stock's configured analysis_timeframe and opening gain filter as eligibility only, not bullish evidence.",
            "Do not use or infer any output, condition, score, or label from the four existing strategies.",
            "If trend, pullback, support hold, or trigger is missing, return WATCH or NO_TRADE."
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
