import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from angelone_provider import get_5m_candles, get_daily_candles, get_nse_eq_token_map
from database import (get_watchlist, save_agent_result, claim_agent_alert, finish_agent_alert, get_agent_setup_state, save_agent_setup_state, clear_expired_agent_setup_state)
from telegram_alerts import send_agent_alert

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
_news_cache = {}
_daily_cache = {}
_signal_state = {}
_signal_state_date = None
_last_run = 0.0


def _parse_rows(rows):
    output = []
    for row in rows or []:
        try:
            stamp = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=IST)
            else:
                stamp = stamp.astimezone(IST)
            output.append({
                "time": stamp, "open": float(row[1]), "high": float(row[2]),
                "low": float(row[3]), "close": float(row[4]),
                "volume": float(row[5] or 0)
            })
        except (ValueError, TypeError, IndexError):
            continue
    return sorted(output, key=lambda x: x["time"])


def _news_for(symbol, company):
    now = time.time()
    cached = _news_cache.get(symbol)
    if cached and now - cached["at"] < 900:
        return cached["data"]
    query = quote(f'"{company or symbol}" India company stock')
    url = f"https://news.google.com/rss/search?q={query}+when:7d&hl=en-IN&gl=IN&ceid=IN:en"
    result = {
        "sentiment": "UNKNOWN", "headlines": [],
        "window": "7 days", "checked_at": datetime.now(IST).isoformat(timespec="minutes"),
        "source": "Google News RSS"
    }
    try:
        response = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        root = ET.fromstring(response.content)
        positive = ("order win", "contract", "profit", "growth", "expansion", "approval", "partnership", "acquisition", "record", "upgrade", "dividend", "capacity", "strong results", "raises guidance")
        negative = ("fraud", "default", "loss", "probe", "ban", "downgrade", "resign", "penalty", "warning", "insolvency", "recall", "investigation", "weak results", "cuts guidance")
        score = 0
        for item in root.findall(".//item")[:10]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            published = (item.findtext("pubDate") or "").strip()
            low = title.lower()
            positive_hits = sum(1 for word in positive if word in low)
            negative_hits = sum(1 for word in negative if word in low)
            headline_sentiment = "POSITIVE" if positive_hits > negative_hits else "NEGATIVE" if negative_hits > positive_hits else "NEUTRAL"
            try:
                published_dt = parsedate_to_datetime(published)
                if published_dt.tzinfo is None:
                    published_dt = published_dt.replace(tzinfo=IST)
                age_days = max(0, (datetime.now(IST) - published_dt.astimezone(IST)).total_seconds() / 86400)
                if age_days > 7.5:
                    continue
            except (TypeError, ValueError, OverflowError):
                age_days = None
            score += positive_hits - negative_hits
            if title:
                result["headlines"].append({
                    "title": title, "url": link, "published": published,
                    "age_days": round(age_days, 1) if age_days is not None else None,
                    "sentiment": headline_sentiment
                })
        result["sentiment"] = "POSITIVE" if score > 0 else "NEGATIVE" if score < 0 else "NEUTRAL" if result["headlines"] else "UNKNOWN"
    except Exception as exc:
        result["error"] = str(exc)[:240]
    _news_cache[symbol] = {"at": now, "data": result}
    return result


def collect_watchlist_news(stocks):
    digest = []
    for stock in stocks or []:
        symbol = str(stock["symbol"])
        company = str(stock["company"] or symbol)
        digest.append({
            "symbol": symbol,
            "company": company,
            "news": _news_for(symbol, company)
        })
    return digest

def _daily_stats(symbol, token, now):
    cache_key = f"{now.date().isoformat()}:{symbol}"
    cached = _daily_cache.get(cache_key)
    if cached and time.time() - cached["at"] < 1800:
        return cached["data"]
    result = {"return_5d": 0.0, "return_10d": 0.0, "return_20d": 0.0, "daily_volume": 0}
    try:
        rows = _parse_rows(get_daily_candles(symbol, token, now, 50))
        if rows:
            completed_days = [row for row in rows if row["time"].date() < now.date()]
            if completed_days:
                closes = [row["close"] for row in completed_days]
                last_close = closes[-1]
                for n, key in ((5, "return_5d"), (10, "return_10d"), (20, "return_20d")):
                    if len(closes) > n and closes[-n-1]:
                        result[key] = round((last_close / closes[-n-1] - 1) * 100, 2)
            today_rows = [row for row in rows if row["time"].date() == now.date()]
            result["daily_volume"] = int(today_rows[-1]["volume"] if today_rows else rows[-1]["volume"])
    except Exception as exc:
        result["error"] = str(exc)[:200]
    _daily_cache[cache_key] = {"at": time.time(), "data": result}
    return result


def _entry_analysis(candles, state, symbol):
    completed = [x for x in candles if x["time"] + timedelta(minutes=5) <= datetime.now(IST)]
    if len(completed) < 15:
        return {"status": "WAITING", "reason": "Waiting for at least 15 completed five-minute candles."}
    last = completed[-1]
    candle_age = datetime.now(IST) - last["time"]
    if last["time"].date() != datetime.now(IST).date() or candle_age > timedelta(minutes=10):
        return {"status": "WAITING", "reason": f"Latest completed five-minute candle is stale ({int(candle_age.total_seconds() // 60)} minutes old); no fresh alert will be generated."}
    prior = completed[:-1]
    lows = [x["low"] for x in prior[-12:]]
    recent_low = min(lows) if lows else last["low"]
    swept = last["low"] < recent_low and last["close"] > recent_low
    body = abs(last["close"] - last["open"])
    bodies = [abs(x["close"] - x["open"]) for x in prior[-8:]]
    median_body = sorted(bodies)[len(bodies)//2] if bodies else 0
    displacement = last["close"] > last["open"] and median_body > 0 and body >= 1.2 * median_body
    fvg_low = fvg_high = None
    if len(completed) >= 3:
        first, middle, third = completed[-3], completed[-2], completed[-1]
        if third["low"] > first["high"]:
            fvg_low, fvg_high = first["high"], third["low"]
    formed = bool(swept and displacement and fvg_low is not None)
    current = state.get(symbol, {})
    candle_id = last["time"].isoformat()
    if formed and current.get("status") != "SETUP_FORMED" and current.get("setup_candle") != candle_id:
        risk_low = min(last["low"], recent_low)
        risk = max(last["close"] - risk_low, 0.01)
        current = {
            "setup_candle": candle_id, "fvg_low": float(fvg_low),
            "fvg_high": float(fvg_high), "stop_loss": float(risk_low),
            "reference_price": float(last["close"]),
            "target_2r": float(last["close"] + 2 * risk),
            "status": "SETUP_FORMED", "last_alert": "EARLY_SETUP",
        }
        state[symbol] = current
        return {
            "status": "SETUP_FORMED", "reason": "Liquidity sweep reclaimed, bullish displacement and bullish FVG detected.",
            "sweep_low": float(last["low"]), "recent_liquidity_low": float(recent_low),
            "displacement_body": round(body, 4), "median_body_8": round(median_body, 4),
            **current
        }
    if current.get("status") == "SETUP_FORMED" and candle_id != current.get("setup_candle"):
        lo, hi = current["fvg_low"], current["fvg_high"]
        if last["low"] <= current["stop_loss"]:
            current["status"] = "INVALIDATED"
            current["invalidation_candle"] = candle_id
            state[symbol] = current
            return {"status": "INVALIDATED", "reason": "Price touched or broke the setup stop level; setup invalidated.", **current}
        retested = last["low"] <= hi and last["high"] >= lo
        reclaimed = last["close"] > (lo + hi) / 2 and last["close"] > last["open"]
        if retested and reclaimed:
            current["status"] = "ENTRY_CONFIRMED"
            current["confirmation_candle"] = candle_id
            current["reference_price"] = float(last["close"])
            current["last_alert"] = "ENTRY_CONFIRMED"
            state[symbol] = current
            return {"status": "ENTRY_CONFIRMED", "reason": "FVG retest held and a bullish five-minute candle closed above the FVG midpoint.", **current}
    if current:
        return {"status": current.get("status", "WAITING"), "reason": "Monitoring the existing FVG setup for a retest and bullish reclaim.", **current}
    return {"status": "WAITING", "reason": "No complete liquidity-sweep + displacement + bullish FVG sequence yet."}


def _volume_stats(candles, daily):
    completed = [x for x in candles if x["time"] + timedelta(minutes=5) <= datetime.now(IST)]
    vols = [x["volume"] for x in completed[-21:-1] if x["volume"] > 0]
    latest = completed[-1]["volume"] if completed else 0
    average = sum(vols) / len(vols) if vols else 0
    return {
        "latest_5m_volume": int(latest),
        "average_20_completed_5m_volume": round(average, 1),
        "relative_volume": round(latest / average, 2) if average else 0,
        **daily
    }


def run_three_agents():
    global _last_run, _signal_state, _signal_state_date
    now = datetime.now(IST)
    if _signal_state_date != now.date().isoformat():
        clear_expired_agent_setup_state(now.date().isoformat())
        _signal_state = get_agent_setup_state(now.date().isoformat())
        _signal_state_date = now.date().isoformat()
    if now.weekday() >= 5 or now.time() < datetime.strptime("09:30", "%H:%M").time() or now.time() > datetime.strptime("15:30", "%H:%M").time():
        return {"checked": 0, "alerts": 0}
    if time.time() - _last_run < 45:
        return {"checked": 0, "alerts": 0}
    _last_run = time.time()
    stocks = get_watchlist(now.date().isoformat())
    if not stocks:
        return {"checked": 0, "alerts": 0, "message": "Today's opening momentum watchlist is empty."}
    tokens = get_nse_eq_token_map([x["symbol"] for x in stocks])
    checked = alerts = 0
    for stock in stocks:
        symbol = stock["symbol"]
        token = tokens.get(symbol)
        if not token:
            continue
        try:
            candles = _parse_rows(get_5m_candles(symbol, token, now))
            if not candles:
                continue
            news = _news_for(symbol, stock["company"] or symbol)
            daily = _daily_stats(symbol, token, now)
            volume = _volume_stats(candles, daily)
            entry = _entry_analysis(candles, _signal_state, symbol)
            if symbol in _signal_state:
                save_agent_setup_state(symbol, now.date().isoformat(), _signal_state[symbol])
            news_score = 1 if news["sentiment"] == "POSITIVE" else -1 if news["sentiment"] == "NEGATIVE" else 0
            vol_score = min(max((volume["relative_volume"] - 1) / 2, 0), 1)
            tech_score = 1 if entry["status"] == "ENTRY_CONFIRMED" else 0.65 if entry["status"] == "SETUP_FORMED" else 0
            confidence = round(max(0, min(100, 20 * (news_score + 1) / 2 + 20 * vol_score + 60 * tech_score)), 1)
            decision = "ENTRY_CONFIRMED" if entry["status"] == "ENTRY_CONFIRMED" else "EARLY_SETUP" if entry["status"] == "SETUP_FORMED" else "WAIT"
            result = {
                "symbol": symbol, "company": stock["company"] or "",
                "trade_date": now.date().isoformat(), "news": news,
                "volume": volume, "entry": entry,
                "decision": decision, "confidence": confidence
            }
            save_agent_result(result)
            checked += 1
            if decision in ("EARLY_SETUP", "ENTRY_CONFIRMED"):
                candle_time = entry.get("confirmation_candle") or entry.get("setup_candle") or candles[-1]["time"].isoformat()
                alert_key = f"{now.date().isoformat()}:{symbol}:{decision}:{candle_time}"
                alert = {"alert_key": alert_key, "symbol": symbol, "alert_type": decision, "timeframe": "5m", "candle_time": candle_time, "payload": result}
                if claim_agent_alert(alert):
                    try:
                        send_agent_alert(alert)
                        finish_agent_alert(alert_key, "sent")
                        alerts += 1
                    except Exception as exc:
                        finish_agent_alert(alert_key, "failed", str(exc))
                        logger.exception("Three-agent Telegram alert failed for %s", symbol)
        except Exception:
            logger.exception("Three-agent analysis failed for %s", symbol)
    return {"checked": checked, "alerts": alerts}
