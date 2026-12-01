import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from database import claim_agent_alert, finish_agent_alert
from global_settings import get_global_settings
from scanner import load_nifty500, calculate_candle_gain
from yfinance_backtest_data import download_yfinance_15m_batch

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
BATCH_SIZE = 40
SESSION_START = time(10, 30)
SESSION_END = time(15, 0)


def scan_intraday_15m_gain_agent(now=None):
    """Alert on qualifying fully completed 15m NSE EQ candles from 10:30 to 15:00 IST."""
    now = (now or datetime.now(IST)).astimezone(IST)
    settings = get_global_settings()
    stats = {"enabled": settings.get("intraday_15m_gain_agent_enabled", True),
             "universe": 0, "downloaded": 0, "checked": 0,
             "matches": 0, "alerts_sent": 0, "errors": []}
    if not stats["enabled"]:
        return stats
    if now.weekday() >= 5 or now.time() < SESSION_START or now.time() > SESSION_END:
        return stats

    universe = load_nifty500()
    stats["universe"] = len(universe)
    trade_date = now.date()
    minimum = float(settings["min_gain_pct"])
    maximum = float(settings["max_gain_pct"])
    gain_mode = settings["gain_mode"]

    for offset in range(0, len(universe), BATCH_SIZE):
        batch = universe[offset:offset + BATCH_SIZE]
        symbols = [item["symbol"] for item in batch]
        try:
            candle_map = download_yfinance_15m_batch(symbols, trade_date, retries=1)
            stats["downloaded"] += len(candle_map)
        except Exception as exc:
            message = f"Yahoo batch starting {symbols[0] if symbols else 'unknown'}: {exc}"
            logger.warning("Intraday 15m gain agent: %s", message)
            stats["errors"].append(message)
            continue

        by_symbol = {item["symbol"]: item for item in batch}
        for symbol, candles in candle_map.items():
            stock = by_symbol.get(symbol, {})
            for candle in candles:
                candle_start = candle["timestamp"].astimezone(IST)
                candle_end = candle_start + timedelta(minutes=15)
                if candle_start.date() != trade_date:
                    continue
                if candle_start.time() < SESSION_START or candle_end.time() > SESSION_END:
                    continue
                # Yahoo timestamps identify the candle start. Never use the live,
                # still-forming bar: the full 15-minute interval must have elapsed.
                if candle_end > now:
                    continue
                stats["checked"] += 1
                try:
                    gain = calculate_candle_gain({
                        "Open": candle["open"], "High": candle["high"],
                        "Low": candle["low"], "Close": candle["close"],
                    }, gain_mode)
                except (TypeError, ValueError, KeyError) as exc:
                    stats["errors"].append(f"{symbol} {candle_start:%H:%M}: invalid OHLC: {exc}")
                    continue
                if not minimum <= gain <= maximum:
                    continue

                stats["matches"] += 1
                candle_key_time = candle_start.strftime("%H%M")
                alert_key = f"intraday_15m_gain:{trade_date.isoformat()}:{symbol}:{candle_key_time}"
                alert = {
                    "alert_key": alert_key,
                    "symbol": symbol,
                    "alert_type": "INTRADAY_15M_GAIN",
                    "timeframe": "15m",
                    "candle_time": candle_start.isoformat(),
                    "payload": {
                        "company": stock.get("company") or symbol,
                        "candle_start": candle_start.isoformat(timespec="minutes"),
                        "candle_end": candle_end.isoformat(timespec="minutes"),
                        "open": float(candle["open"]),
                        "high": float(candle["high"]),
                        "low": float(candle["low"]),
                        "close": float(candle["close"]),
                        "gain_pct": round(gain, 4),
                        "gain_mode": gain_mode,
                        "minimum_gain_pct": minimum,
                        "maximum_gain_pct": maximum,
                        "data_source": "Yahoo Finance",
                        "confirmed_at": now.isoformat(timespec="seconds"),
                    },
                }
                if not claim_agent_alert(alert):
                    continue
                try:
                    from telegram_alerts import send_intraday_15m_gain_alert
                    send_intraday_15m_gain_alert(alert)
                    finish_agent_alert(alert_key, "sent", "")
                    stats["alerts_sent"] += 1
                except Exception as exc:
                    finish_agent_alert(alert_key, "failed", str(exc))
                    stats["errors"].append(f"{symbol} {candle_start:%H:%M}: Telegram failed: {exc}")

    logger.info("Intraday 15m gain agent result: %s", stats)
    return stats
