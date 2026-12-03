import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_5m_candles, get_nse_eq_token_map
from database import (
    claim_agent_alert,
    finish_agent_alert,
    get_watchlist,
)
from fib_strategy import normalize_candle_rows
from opening_range_strategy import detect_live_opening_range_buy

from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_opening_range_watchlist(trade_date=None):
    if not get_global_settings()["strategy_1_enabled"]:
        return {"enabled": False, "checked": 0, "alerts_sent": 0, "errors": ["Opening Range strategy is disabled in Global Settings."]}
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Opening-range live monitoring only runs for today's watchlist.")
    if now.weekday() >= 5:
        raise RuntimeError("NSE is closed on weekends.")
    if now.time() < time(9, 46) or now.time() > time(10, 5):
        raise RuntimeError("Opening-range breakout monitoring runs from 9:46 AM to 10:05 AM IST.")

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
            raw = get_5m_candles(symbol, token, now)
            candles = normalize_candle_rows(raw, IST)
            signal = detect_live_opening_range_buy(candles, now)
            stats["checked"] += 1
            if not signal:
                continue

            breakout_time = signal["breakout_5m_time"]
            age = now - (breakout_time + timedelta(minutes=5))
            if age < timedelta(0) or age > timedelta(minutes=10):
                logger.info(
                    "Skipping stale opening-range breakout for %s at %s (age %s)",
                    symbol, breakout_time, age,
                )
                continue

            risk_points = float(signal["range_high"]) - float(signal["range_low"])
            if risk_points <= 0:
                continue
            alert_key = f"opening_range_buy:{trade_date.isoformat()}:{symbol}"
            alert = {
                "alert_key": alert_key,
                "symbol": symbol,
                "alert_type": "OPENING_RANGE_BUY",
                "timeframe": "15m",
                "candle_time": breakout_time.isoformat(),
                "payload": {
                    "company": str(stock["company"] or symbol),
                    **{
                        key: value.isoformat() if isinstance(value, datetime) else value
                        for key, value in signal.items()
                    },
                    "target_2r_reference": float(signal["range_high"]) + 2 * risk_points,
                    "breakout_detection_time": now.isoformat(timespec="seconds"),
                },
            }
            if not claim_agent_alert(alert):
                continue

            try:
                from ml_learning import enrich_signal_with_models
                alert = enrich_signal_with_models(alert, "strategy_1", candles)
                import telegram_alerts
                telegram_alerts.send_opening_range_alert(alert)
                finish_agent_alert(alert_key, "sent", "")
                stats["alerts_sent"] += 1
            except Exception as exc:
                finish_agent_alert(alert_key, "failed", str(exc))
                stats["errors"].append(f"{symbol}: Telegram alert failed: {exc}")
        except Exception as exc:
            logger.exception("Opening-range monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")

    return stats
