import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from box_range_strategy import detect_box_range_breakout
from database import claim_agent_alert, finish_agent_alert, get_watchlist
from fib_strategy import normalize_candle_rows
from opening_range_strategy import is_opening_gain_eligible
def send_box_range_breakout_alert(alert):
    import html
    import requests
    from constant import get_telegram_credentials

    credentials = get_telegram_credentials(required=True)
    token = credentials["bot_token"]
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    message = (
        "🟢 <b>CRT BOX RANGE BREAKOUT + RETEST BUY</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"📦 <b>Box:</b> <code>₹{float(payload.get('box_low', 0)):.2f} – ₹{float(payload.get('box_high', 0)):.2f}</code>\n"
        f"💰 <b>BUY reference:</b> <code>₹{float(payload.get('entry_price', 0)):.2f}</code>\n"
        f"🛑 <b>Invalidation:</b> <code>₹{float(payload.get('stop_price', 0)):.2f}</code>\n"
        f"🕒 <b>Confirmed:</b> <code>{html.escape(str(payload.get('signal_time', '')))}</code>\n\n"
        "⚠️ Research alert only. No order is placed."
    )
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": credentials["chat_id"], "text": message, "parse_mode": "HTML"},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(result.get("description", "Telegram rejected the CRT alert."))
    return result

from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_box_range_watchlist(trade_date=None):
    if not get_global_settings()["strategy_4_enabled"]:
        return {"enabled": False, "checked": 0, "alerts_sent": 0, "errors": ["Box Range Breakout strategy is disabled in Global Settings."]}
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Live Strategy 4 monitoring only runs for today's opening watchlist.")
    if now.weekday() >= 5:
        raise RuntimeError("NSE is closed on weekends.")
    if now.time() < time(9, 46) or now.time() > time(15, 31):
        raise RuntimeError("Strategy 4 monitoring runs from 9:46 AM to 3:31 PM IST.")

    watchlist = get_watchlist(trade_date.isoformat())
    stats = {"stocks": len(watchlist), "checked": 0, "alerts_sent": 0, "errors": [], "missing_tokens": []}
    if not watchlist:
        stats["errors"].append("Today's opening watchlist is empty.")
        return stats

    symbols = [str(item["symbol"]).upper() for item in watchlist]
    token_map = get_nse_eq_token_map(symbols)
    for stock in watchlist:
        symbol = str(stock["symbol"]).upper()
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            continue
        try:
            raw = get_15m_candles(symbol, token, trade_date, now)
            candles = normalize_candle_rows(raw, IST)
            eligibility = next(
                (item for item in candles if item["timestamp"].date() == trade_date
                 and item["timestamp"].time().replace(tzinfo=None) == time(9, 15)),
                None,
            )
            completed = [
                item for item in candles
                if item["timestamp"].date() == trade_date
                and time(9, 15) <= item["timestamp"].time().replace(tzinfo=None) < time(15, 30)
                and item["timestamp"] + timedelta(minutes=15) <= now
            ]
            stats["checked"] += 1
            if not is_opening_gain_eligible(eligibility):
                continue
            signal = detect_box_range_breakout(completed)
            if not signal:
                continue

            signal_time = signal["signal_time"]
            age = now - (signal_time + timedelta(minutes=15))
            if age < timedelta(0) or age > timedelta(minutes=20):
                continue
            risk = float(signal["entry_price"]) - float(signal["stop_price"])
            if risk <= 0:
                continue

            alert_key = f"box_range_s4:{trade_date.isoformat()}:{symbol}"
            alert = {
                "alert_key": alert_key,
                "symbol": symbol,
                "alert_type": "BOX_RANGE_BREAKOUT_RETEST_S4_BUY",
                "timeframe": "15m",
                "candle_time": signal_time.isoformat(),
                "payload": {
                    "company": str(stock["company"] or symbol),
                    **{key: value.isoformat() if isinstance(value, (date, datetime)) else value
                       for key, value in signal.items()},
                    "eligibility_candle_gain_pct": float(stock.get("gain_pct", 0) or 0),
                    "target_2r_reference": float(signal["entry_price"]) + 2 * risk,
                    "detection_time": now.isoformat(timespec="seconds"),
                },
            }
            if not claim_agent_alert(alert):
                continue
            try:
                from ml_learning import enrich_signal_with_models
                alert = enrich_signal_with_models(alert, "strategy_4", completed)
                send_box_range_breakout_alert(alert)
                finish_agent_alert(alert_key, "sent", "")
                stats["alerts_sent"] += 1
            except Exception as exc:
                finish_agent_alert(alert_key, "failed", str(exc))
                stats["errors"].append(f"{symbol}: Telegram alert failed: {exc}")
        except Exception as exc:
            logger.exception("Strategy 4 monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")
    return stats
