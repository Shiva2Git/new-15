import html
import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import claim_agent_alert, finish_agent_alert, get_app_setting, get_watchlist, set_app_setting, save_ai_reversal_review
from fib_strategy import normalize_candle_rows
from reversal_ai import analyze_reversal_candidates, get_active_reversal_provider, resolve_provider_model
from multi_timeframe import aggregate_5m_to_15m, build_timeframe_payload, get_timeframe_readiness
from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
BATCH_SIZE = 6
MIN_CONFIDENCE = 75
MAX_SIGNAL_AGE = timedelta(minutes=30)
MAX_ENTRY_DISTANCE_PCT = 1.5


def _download_yfinance_candles(symbol, interval, now):
    local_now = now.astimezone(IST)
    lookback_days = 14 if interval == "60m" else 1
    start = (local_now.date() - timedelta(days=lookback_days)).isoformat()
    end = (local_now.date() + timedelta(days=1)).isoformat()
    data = yf.download(
        f"{symbol}.NS",
        start=start,
        end=end,
        interval=interval,
        auto_adjust=False,
        prepost=False,
        progress=False,
        threads=False,
        timeout=20,
    )
    if data is None or data.empty:
        raise RuntimeError(f"Yahoo Finance returned no {interval} candles for {symbol}.")
    if isinstance(data.columns, pd.MultiIndex):
        required = {"Open", "High", "Low", "Close"}
        for level in range(data.columns.nlevels):
            if required.issubset(set(data.columns.get_level_values(level))):
                data.columns = data.columns.get_level_values(level)
                break
    required = ("Open", "High", "Low", "Close")
    if any(column not in data.columns for column in required):
        raise RuntimeError(f"Yahoo Finance returned an invalid {interval} OHLC schema for {symbol}.")
    rows = []
    for stamp, candle in data.iterrows():
        timestamp = pd.Timestamp(stamp)
        timestamp = timestamp.tz_localize(IST) if timestamp.tzinfo is None else timestamp.tz_convert(IST)
        volume_value = candle.get("Volume", 0)
        volume = int(float(volume_value)) if pd.notna(volume_value) else 0
        rows.append([
            timestamp.isoformat(),
            float(candle["Open"]),
            float(candle["High"]),
            float(candle["Low"]),
            float(candle["Close"]),
            volume,
        ])
    if not rows:
        raise RuntimeError(f"Yahoo Finance returned no usable {interval} candles for {symbol}.")
    return rows


def _get_candles_with_yfinance_fallback(fetcher, symbol, interval, now):
    try:
        return fetcher(), "Angel One SmartAPI"
    except Exception as angel_error:
        if not _is_rate_limit_error(angel_error):
            raise
        try:
            fallback_rows = _download_yfinance_candles(symbol, interval, now)
            return fallback_rows, "Yahoo Finance fallback after Angel One rate limit"
        except Exception as fallback_error:
            raise RuntimeError(
                f"Angel One rate limit for {interval} ({angel_error}); "
                f"Yahoo Finance fallback failed: {fallback_error}"
            ) from fallback_error


def _completed_candles(raw, trade_date, now, interval_minutes=15):
    candles = normalize_candle_rows(raw, IST)
    return [
        candle for candle in candles
        if candle["timestamp"].date() == trade_date
        and time(9, 15) <= candle["timestamp"].time().replace(tzinfo=None) < time(15, 30)
        and candle["timestamp"] + timedelta(minutes=interval_minutes) <= now
    ]


def _completed_one_hour_candles(raw, now):
    """Keep genuine completed 1H candles across prior sessions for trend context."""
    candles = normalize_candle_rows(raw, IST)
    return [
        candle for candle in candles
        if candle["timestamp"] + timedelta(minutes=60) <= now
    ]


def _is_rate_limit_error(message):
    lowered = str(message or "").lower()
    return any(term in lowered for term in (
        "rate-limit", "rate-limited", "temporarily rate", "rate limit",
        "cooldown active", "shared cooldown", "exceeding access rate",
        "too many requests", "http 429", "http 403", "access denied",
    ))


def _validate_candidate(candidate, stock, candles, candles_5m, now):
    if not isinstance(candidate, dict):
        return None, "AI candidate is not an object."
    symbol = str(candidate.get("symbol", "")).strip().upper()
    if symbol != str(stock["symbol"]).strip().upper():
        return None, "Returned symbol does not match the selected stock."
    if str(candidate.get("decision", "")).upper() != "BUY":
        return None, "AI classified this stock as WATCH or NO_TRADE."
    try:
        confidence = int(candidate.get("confidence"))
        entry = float(candidate["entry_price"])
        stop = float(candidate["stop_loss"])
        target_1 = float(candidate["target_1"])
        target_2 = float(candidate["target_2"])
        reversal_time = datetime.fromisoformat(str(candidate["reversal_candle_time"]))
    except (TypeError, ValueError, KeyError):
        return None, "AI response is missing valid confidence, price or candle-time fields."
    if confidence < MIN_CONFIDENCE:
        return None, f"Confidence below {MIN_CONFIDENCE}%."
    if not (0 < stop < entry < target_1 <= target_2):
        return None, "Entry, stop and targets do not form a valid long setup."
    by_time = {c["timestamp"]: c for c in candles_5m}
    if reversal_time not in by_time:
        return None, "Reversal trigger timestamp is not in the supplied completed 5-minute candles."
    if not candles_5m or reversal_time != candles_5m[-1]["timestamp"]:
        return None, "BUY must trigger on the latest completed 5-minute candle."
    age = now - (reversal_time + timedelta(minutes=5))
    if age < timedelta(0) or age > MAX_SIGNAL_AGE:
        return None, "Reversal confirmation is not fresh."
    latest_close = float(candles_5m[-1]["close"])
    if latest_close <= stop:
        return None, "Latest completed close has already invalidated the proposed stop."
    if abs(latest_close / entry - 1) * 100 > MAX_ENTRY_DISTANCE_PCT:
        return None, "Current price has moved too far from the proposed entry."
    evidence_times = candidate.get("evidence_candle_times") or []
    allowed_times = {x.isoformat() for x in by_time}
    if not evidence_times or any(str(item) not in allowed_times for item in evidence_times):
        return None, "Evidence timestamps must match supplied completed 5-minute candles."
    rationale = str(candidate.get("rationale", "")).strip()
    invalidation = str(candidate.get("invalidation", "")).strip()
    trend_structure = str(candidate.get("trend_structure", "")).strip()
    pullback_zone = str(candidate.get("pullback_zone", "")).strip()
    trigger_evidence = str(candidate.get("trigger_evidence", "")).strip()
    if not rationale or not invalidation:
        return None, "Rationale or invalidation explanation is missing."
    if not trend_structure or not pullback_zone or not trigger_evidence:
        return None, "Bullish structure, pullback zone, and current trigger evidence are required for a BUY."
    return {
        "confidence": confidence,
        "reversal_type": str(candidate.get("reversal_type", "Bullish pullback"))[:100],
        "trend_structure": trend_structure[:350],
        "pullback_zone": pullback_zone[:350],
        "trigger_evidence": trigger_evidence[:350],
        "reversal_candle_time": reversal_time.isoformat(),
        "evidence_candle_times": [str(x) for x in evidence_times[:6]],
        "entry_price": entry,
        "stop_loss": stop,
        "target_1": target_1,
        "target_2": target_2,
        "rationale": rationale[:1200],
        "invalidation": invalidation[:500],
        "latest_close": latest_close,
        "gain_pct": float(stock.get("gain_pct", 0) or 0),
        "company": str(stock.get("company") or symbol),
    }, None


def monitor_oxion_reversals(trade_date=None):
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("OxionAI live reversal monitoring only runs for today's selected watchlist.")
    if now.weekday() >= 5:
        raise RuntimeError("NSE is closed on weekends.")
    if not (time(9, 46) <= now.time() <= time(15, 31)):
        raise RuntimeError("OxionAI reversal monitoring runs from 9:46 AM to 3:31 PM IST.")

    from angelone_provider import get_1h_candles, get_5m_candles, get_nse_eq_token_map
    settings = get_global_settings()
    analysis_timeframe = settings["timeframe"]
    analysis_minutes = settings["timeframe_minutes"]
    interval_names = {"5m": "FIVE_MINUTE", "15m": "FIFTEEN_MINUTE", "1h": "ONE_HOUR"}
    from telegram_alerts import send_oxion_reversal_alert

    watchlist = get_watchlist(trade_date.isoformat())
    stale_rows = [
        row for row in watchlist
        if str(row["analysis_timeframe"] or "15m") != analysis_timeframe
        or round(float(row["min_gain_pct"]), 4) != round(settings["min_gain_pct"], 4)
        or round(float(row["max_gain_pct"]), 4) != round(settings["max_gain_pct"], 4)
        or str(row["gain_mode"] or "open_close") != settings["gain_mode"]
    ]
    stats = {
        "selected_stocks": len(watchlist), "checked": 0, "model_calls": 0,
        "buy_alerts_sent": 0, "watch": 0, "no_trade": 0,
        "rejected_buy_candidates": [], "errors": [], "missing_tokens": [],
        "waiting_for_data": 0, "data_readiness": [],
    }
    if stale_rows:
        message = "Saved watchlist uses different global timeframe or gain settings. Run the opening scanner again before AI analysis."
        stats["errors"].append(message)
        save_ai_reversal_review({
            "trade_date": trade_date.isoformat(),
            "symbol": "MONITOR",
            "review_time": now.isoformat(timespec="seconds"),
            "provider": get_active_reversal_provider(),
            "status": "STALE_WATCHLIST",
            "validation_reason": message,
        })
        return stats
    if not watchlist:
        stats["errors"].append("Today's selected-timeframe opening watchlist is empty.")
        provider = get_active_reversal_provider()
        try:
            model_name = resolve_provider_model(provider)
        except Exception:
            model_name = ""
        save_ai_reversal_review({
            "trade_date": trade_date.isoformat(),
            "symbol": "MONITOR",
            "review_time": now.isoformat(timespec="seconds"),
            "provider": provider,
            "model": model_name,
            "status": "NO_WATCHLIST",
            "validation_reason": "No saved opening-momentum watchlist exists for this trading date; no stocks were submitted to AI.",
        })
        return stats

    provider = get_active_reversal_provider()
    try:
        model_name = resolve_provider_model(provider)
    except Exception as exc:
        model_name = ""
        stats["errors"].append(f"{provider} model configuration: {exc}")

    data_sources_by_symbol = {}

    def record_review(symbol, status, decision="", confidence=None, rationale="", validation_reason="", candle_time="", telegram_status="", telegram_error="", payload=None, review_provider=None, review_model=None):
        review_payload = dict(payload) if isinstance(payload, dict) else {}
        if symbol in data_sources_by_symbol:
            review_payload.setdefault("_data_sources", data_sources_by_symbol[symbol])
        review_payload.setdefault("_review_settings", {
            "analysis_timeframe": analysis_timeframe,
            "min_gain_pct": settings["min_gain_pct"],
            "max_gain_pct": settings["max_gain_pct"],
            "gain_mode": settings["gain_mode"],
        })
        save_ai_reversal_review({
            "trade_date": trade_date.isoformat(),
            "symbol": symbol,
            "review_time": now.isoformat(timespec="seconds"),
            "candle_time": candle_time,
            "provider": review_provider or provider,
            "model": review_model or model_name,
            "status": status,
            "decision": decision,
            "confidence": confidence,
            "rationale": rationale,
            "validation_reason": validation_reason,
            "telegram_status": telegram_status,
            "telegram_error": telegram_error,
            "payload": review_payload,
        })

    selected = []
    for stock in watchlist:
        try:
            gain = float(stock["gain_pct"])
        except (TypeError, ValueError):
            continue
        if settings["min_gain_pct"] <= gain <= settings["max_gain_pct"]:
            selected.append(stock)
    if not selected:
        stats["errors"].append(f"No watchlist stocks satisfy the global {analysis_timeframe} {settings['min_gain_pct']:.2f}%-{settings['max_gain_pct']:.2f}% opening gain rule.")
        for stock in watchlist:
            record_review(stock["symbol"], "SKIPPED_GAIN", validation_reason=f"Opening gain recalculation was outside {settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}%.")
        return stats

    symbols = [str(stock["symbol"]).upper() for stock in selected]
    token_map = get_nse_eq_token_map(symbols)
    missing_symbols = [symbol for symbol in symbols if symbol not in token_map]
    if missing_symbols:
        try:
            refreshed_tokens = get_nse_eq_token_map(missing_symbols, force_refresh=True)
            token_map.update(refreshed_tokens)
        except Exception:
            logger.exception("Angel One instrument master refresh failed for missing symbols: %s", missing_symbols)
    prepared = []
    stock_by_symbol = {}
    data_batch_size = 4
    cursor_key = f"oxion_data_cursor:{trade_date.isoformat()}"
    try:
        start_index = int(get_app_setting(cursor_key, "0") or 0) % len(selected)
    except (TypeError, ValueError):
        start_index = 0
    rotated_selected = selected[start_index:] + selected[:start_index]
    cycle_selected = rotated_selected[:data_batch_size]
    next_cursor = (start_index + len(cycle_selected)) % len(selected)
    stats["cycle_stocks"] = [str(item["symbol"]).upper() for item in cycle_selected]
    rate_limited = False

    for cycle_index, stock in enumerate(cycle_selected):
        symbol = str(stock["symbol"]).upper()
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            record_review(symbol, "WAITING_FOR_DATA", validation_reason="Angel One EQ instrument token was not found.")
            continue
        try:
            # Fetch only the two source intervals required for MTF analysis.
            # The 15m series is aggregated from completed 5m candles to avoid
            # a third Angel One historical API request for every stock.
            raw_1h, source_1h = _get_candles_with_yfinance_fallback(
                lambda: get_1h_candles(symbol, token, now), symbol, "60m", now
            )
            raw_5m, source_5m = _get_candles_with_yfinance_fallback(
                lambda: get_5m_candles(symbol, token, now), symbol, "5m", now
            )
            data_sources_by_symbol[symbol] = {
                "1h": source_1h,
                "5m": source_5m,
                "15m": "Aggregated from completed 5m candles",
            }
            candles_1h = _completed_one_hour_candles(raw_1h, now)
            candles_5m = [
                item for item in normalize_candle_rows(raw_5m, IST)
                if item["timestamp"].date() == trade_date
                and time(9, 15) <= item["timestamp"].time().replace(tzinfo=None) < time(15, 30)
                and item["timestamp"] + timedelta(minutes=5) <= now
            ]
            candles_15m = aggregate_5m_to_15m(candles_5m, now)
            if analysis_timeframe == "5m":
                opening_candles = candles_5m
            elif analysis_timeframe == "1h":
                opening_candles = _completed_candles(raw_1h, trade_date, now, 60)
            else:
                opening_candles = _completed_candles(
                    [
                        [
                            item["timestamp"], item["open"], item["high"],
                            item["low"], item["close"], item["volume"],
                        ]
                        for item in candles_15m
                    ],
                    trade_date, now, 15
                )
            eligibility = next(
                (item for item in opening_candles if item["timestamp"].time().replace(tzinfo=None) == time(9, 15)),
                None,
            )
            if not eligibility:
                stats["waiting_for_data"] += 1
                record_review(symbol, "WAITING_FOR_DATA", validation_reason=f"Completed 09:15 opening {analysis_timeframe} candle is unavailable.")
                stats["data_readiness"].append({
                    "symbol": symbol,
                    "ready": False,
                    "reason": f"The completed 09:15 {analysis_timeframe} opening candle is not available yet.",
                })
                continue
            gain_mode = str(stock["gain_mode"] or "open_close").strip().lower()
            if gain_mode == "low_high":
                base = float(eligibility["low"])
                opening_gain = ((float(eligibility["high"]) - base) / base * 100) if base > 0 else -999
            else:
                base = float(eligibility["open"])
                opening_gain = ((float(eligibility["close"]) - base) / base * 100) if base > 0 else -999
            if not settings["min_gain_pct"] <= opening_gain <= settings["max_gain_pct"]:
                record_review(symbol, "SKIPPED_GAIN", validation_reason=f"Recalculated {analysis_timeframe} opening gain {opening_gain:.2f}% is outside {settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}%.", candle_time=eligibility["timestamp"].isoformat())
                continue
            cutoff = datetime.now(IST)
            readiness = get_timeframe_readiness(
                candles_1h, candles_15m, candles_5m, cutoff
            )
            if not readiness["ready"]:
                stats["waiting_for_data"] += 1
                record_review(symbol, "WAITING_FOR_DATA", validation_reason="Required completed timeframe candles are not ready: " + str(readiness.get("missing", {})), candle_time=candles_5m[-1]["timestamp"].isoformat() if candles_5m else "")
                stats["data_readiness"].append({
                    "symbol": symbol,
                    "ready": False,
                    "counts": readiness["counts"],
                    "required": readiness["required"],
                    "missing": readiness["missing"],
                })
                continue
            payload = build_timeframe_payload(
                symbol, str(stock["company"] or symbol), opening_gain,
                candles_1h, candles_15m, candles_5m, cutoff,
                analysis_timeframe, settings["gain_mode"]
            )
            if not payload:
                stats["waiting_for_data"] += 1
                record_review(symbol, "WAITING_FOR_DATA", validation_reason="Timeframe payload could not be prepared from completed candles.", candle_time=candles_5m[-1]["timestamp"].isoformat() if candles_5m else "")
                stats["data_readiness"].append({
                    "symbol": symbol,
                    "ready": False,
                    "reason": "Timeframe data changed during preparation; retry on the next monitor cycle.",
                })
                continue
            prepared.append(payload)
            stock_by_symbol[symbol] = (stock, candles_15m, candles_5m)
            stats["checked"] += 1
        except Exception as exc:
            message = str(exc)
            logger.exception("OxionAI candle preparation failed for %s", symbol)
            is_rate_limited = _is_rate_limit_error(message)
            if is_rate_limited:
                rate_limited = True
                next_cursor = (start_index + cycle_index) % len(selected)
                stats["waiting_for_data"] += 1
                record_review(
                    symbol, "WAITING_FOR_DATA",
                    validation_reason="Angel One historical-data rate limit is active. This stock is deferred and will be retried on the next monitor cycle."
                )
                for pending in cycle_selected[cycle_index + 1:]:
                    pending_symbol = str(pending["symbol"]).upper()
                    stats["waiting_for_data"] += 1
                    record_review(
                        pending_symbol, "WAITING_FOR_DATA",
                        validation_reason="Deferred because Angel One rate-limit cooldown stopped this monitor cycle before data retrieval."
                    )
                stats["data_readiness"].append({
                    "symbol": symbol,
                    "ready": False,
                    "reason": "Angel One rate-limit cooldown; retry scheduled for a later monitor cycle."
                })
                break
            stats["errors"].append(f"{symbol}: {message}")
            record_review(symbol, "DATA_ERROR", validation_reason=message)

    set_app_setting(cursor_key, str(next_cursor))
    stats["data_batch_size"] = len(cycle_selected)
    stats["rate_limited"] = rate_limited

    fresh_prepared = []
    for item in prepared:
        latest_time = item['timeframes']['5m'][-1]['timestamp']
        setting_key = f"oxion_last_analyzed:{trade_date.isoformat()}:{item['symbol']}"
        if get_app_setting(setting_key, '') != latest_time:
            fresh_prepared.append(item)
    prepared = fresh_prepared
    stats['awaiting_new_candle'] = len(prepared)
    if not prepared:
        return stats

    analyzed_symbols = set()
    for offset in range(0, len(prepared), BATCH_SIZE):
        batch = prepared[offset:offset + BATCH_SIZE]
        batch_symbols = {item["symbol"] for item in batch}
        returned_symbols = set()
        seen_symbols = set()
        try:
            response = analyze_reversal_candidates(batch)
            stats["model_calls"] += 1
            response_provider = str(response.get("provider") or provider)
            response_model = str(response.get("model") or model_name)
            candidates = response.get("candidates")
            if not isinstance(candidates, list):
                raise RuntimeError("AI response has no candidates array.")
            for candidate in candidates:
                symbol = str(candidate.get("symbol", "")).strip().upper() if isinstance(candidate, dict) else ""
                if symbol not in batch_symbols:
                    stats["rejected_buy_candidates"].append(f"{symbol or 'UNKNOWN'}: symbol was not in the requested AI batch.")
                    continue
                if symbol in seen_symbols:
                    stats["rejected_buy_candidates"].append(f"{symbol}: duplicate candidate returned by the AI.")
                    continue
                seen_symbols.add(symbol)
                returned_symbols.add(symbol)
                decision = str(candidate.get("decision", "UNKNOWN")).upper()
                confidence = candidate.get("confidence")
                rationale = str(candidate.get("rationale") or "")
                candidate_time = str(candidate.get("reversal_candle_time") or next((item["timeframes"]["5m"][-1]["timestamp"] for item in batch if item["symbol"] == symbol), ""))
                if decision == "WATCH":
                    stats["watch"] += 1
                    record_review(symbol, "REVIEWED", decision, confidence, rationale, candle_time=candidate_time, payload=candidate, review_provider=response_provider, review_model=response_model)
                    continue
                if decision != "BUY":
                    stats["no_trade"] += 1
                    record_review(symbol, "REVIEWED", decision, confidence, rationale, candle_time=candidate_time, payload=candidate, review_provider=response_provider, review_model=response_model)
                    continue
                stock, candles, candles_5m = stock_by_symbol[symbol]
                valid, reason = _validate_candidate(candidate, stock, candles, candles_5m, now)
                if reason:
                    stats["rejected_buy_candidates"].append(f"{symbol}: {reason}")
                    record_review(symbol, "BUY_REJECTED", decision, confidence, rationale, reason, candidate_time, payload=candidate, review_provider=response_provider, review_model=response_model)
                    continue
                signal_time = valid["reversal_candle_time"]
                alert_key = f"oxion_reversal:{trade_date.isoformat()}:{symbol}:{signal_time}"
                alert = {
                    "alert_key": alert_key,
                    "symbol": symbol,
                    "alert_type": "AI_PULLBACK_BUY",
                    "timeframe": "5m",
                    "candle_time": signal_time,
                    "payload": {
                        **valid,
                        "model": response.get("model", ""),
                        "provider": response.get("provider", ""),
                        "usage": response.get("usage", {}),
                        "opening_candle_rule": f"09:15 {analysis_timeframe} gain {settings['min_gain_pct']:.2f}%-{settings['max_gain_pct']:.2f}%",
                        "analysis_timeframe": analysis_timeframe,
                    },
                }
                if not claim_agent_alert(alert):
                    record_review(symbol, "BUY_CONFIRMED", "BUY", valid["confidence"], valid["rationale"], telegram_status="ALREADY_SENT_OR_IN_PROGRESS", candle_time=signal_time, payload=valid, review_provider=response_provider, review_model=response_model)
                    continue
                try:
                    send_oxion_reversal_alert(alert)
                    finish_agent_alert(alert_key, "sent", "")
                    record_review(symbol, "BUY_ALERT_SENT", "BUY", valid["confidence"], valid["rationale"], telegram_status="SENT", candle_time=signal_time, payload=valid, review_provider=response_provider, review_model=response_model)
                    stats["buy_alerts_sent"] += 1
                except Exception as exc:
                    finish_agent_alert(alert_key, "failed", str(exc))
                    record_review(symbol, "BUY_ALERT_FAILED", "BUY", valid["confidence"], valid["rationale"], telegram_status="FAILED", telegram_error=str(exc), candle_time=signal_time, payload=valid, review_provider=response_provider, review_model=response_model)
                    stats["errors"].append(f"{symbol}: Telegram delivery failed: {exc}")
            missing_symbols = sorted(batch_symbols - returned_symbols)
            for symbol in missing_symbols:
                stats["errors"].append(
                    f"{symbol}: AI omitted this stock; it remains eligible for retry on the next monitor cycle."
                )
                latest_time = next((item["timeframes"]["5m"][-1]["timestamp"] for item in batch if item["symbol"] == symbol), "")
                record_review(symbol, "AI_OMITTED", "ERROR", validation_reason="AI response omitted this requested stock.", candle_time=latest_time, review_provider=response_provider, review_model=response_model)
            for item in batch:
                symbol = item["symbol"]
                if symbol not in returned_symbols:
                    continue
                setting_key = f"oxion_last_analyzed:{trade_date.isoformat()}:{symbol}"
                set_app_setting(setting_key, item["timeframes"]["5m"][-1]["timestamp"])
                analyzed_symbols.add(symbol)
        except Exception as exc:
            logger.exception("AI reversal analysis failed")
            stats["errors"].append(f"AI batch {offset // BATCH_SIZE + 1}: {exc}")
            for item in batch:
                symbol = item["symbol"]
                latest_time = item["timeframes"]["5m"][-1]["timestamp"]
                record_review(symbol, "AI_ERROR", "ERROR", validation_reason=str(exc), candle_time=latest_time)

    stats["ready_for_ai"] = len(prepared)
    stats["analyzed_symbols"] = len(analyzed_symbols)
    stats["unanswered_symbols"] = max(0, len(prepared) - len(analyzed_symbols))
    return stats
