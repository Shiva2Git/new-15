import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from bullish_reversal_strategy import detect_bullish_reversal_breakout
from database import claim_agent_alert, finish_agent_alert, get_watchlist
from fib_strategy import normalize_candle_rows

from telegram_alerts import send_bullish_reversal_alert

from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_bullish_reversal_watchlist(trade_date=None):
    if not get_global_settings()["strategy_3_enabled"]:
        return {"enabled": False, "checked": 0, "alerts_sent": 0, "errors": ["Price Action Bullish Reversal strategy is disabled in Global Settings."]}
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Live bullish-reversal monitoring only runs for today's opening watchlist.")
    if now.weekday() >= 5:
        raise RuntimeError("NSE is closed on weekends.")
    if now.time() < time(10, 0) or now.time() > time(15, 31):
        raise RuntimeError("Strategy 3 monitoring runs from 10:00 AM to 3:31 PM IST.")

    watchlist = get_watchlist(trade_date.isoformat())
    stats = {
        "stocks": len(watchlist),
        "checked": 0,
        "alerts_sent": 0,
        "errors": [],
        "missing_tokens": [],
    }
    if not watchlist:
        stats["errors"].append("Today's opening watchlist is empty.")
        return stats

    symbols = [str(stock["symbol"]).upper() for stock in watchlist]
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
            eligibility_candle = next((c for c in candles if c["timestamp"].date() == trade_date and c["timestamp"].time().replace(tzinfo=None) == time(9, 15)), None)
            completed = [
                candle for candle in candles
                if candle["timestamp"].date() == trade_date
                and time(9, 15) <= candle["timestamp"].time().replace(tzinfo=None) < time(15, 30)
                and candle["timestamp"] + timedelta(minutes=15) <= now
            ]
            stats["checked"] += 1
            signal = detect_bullish_reversal_breakout(completed, trade_date, eligibility_candle)
            if signal is None:
                continue

            signal_time = signal["confirmation_candle_time"]
            age = now - (signal_time + timedelta(minutes=15))
            if age < timedelta(0) or age > timedelta(minutes=20):
                logger.info("Skipping stale Strategy 3 signal for %s at %s (age %s)", symbol, signal_time, age)
                continue

            risk = float(signal["entry_level"]) - float(signal["invalidation_level"])
            if risk <= 0:
                continue
            alert_key = f"bullish_reversal_s3:{trade_date.isoformat()}:{symbol}"
            alert = {
                "alert_key": alert_key,
                "symbol": symbol,
                "alert_type": "BULLISH_REVERSAL_S3_BUY",
                "timeframe": "15m",
                "candle_time": signal_time.isoformat(),
                "payload": {
                    "company": str(stock["company"] or symbol),
                    **{
                        key: value.isoformat() if isinstance(value, (date, datetime)) else value
                        for key, value in signal.items()
                    },
                    "target_2r_reference": float(signal["entry_level"]) + 2 * risk,
                    "breakout_detection_time": now.isoformat(timespec="seconds"),
                },
            }
            if not claim_agent_alert(alert):
                continue
            try:
                from ml_learning import enrich_signal_with_models
                alert = enrich_signal_with_models(alert, "strategy_3", completed)
                send_bullish_reversal_alert(alert)
                finish_agent_alert(alert_key, "sent", "")
                stats["alerts_sent"] += 1
            except Exception as exc:
                finish_agent_alert(alert_key, "failed", str(exc))
                stats["errors"].append(f"{symbol}: Telegram alert failed: {exc}")
        except Exception as exc:
            logger.exception("Strategy 3 monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")
    return stats
