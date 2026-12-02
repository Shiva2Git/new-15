import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from database import (
    claim_agent_alert,
    finish_agent_alert,
    save_intraday_15m_gain_scan_log,
)
from global_settings import get_global_settings
from scanner import load_nifty500, calculate_candle_gain
from yfinance_backtest_data import download_yfinance_15m_batch

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
BATCH_SIZE = 40
SESSION_START = time(10, 30)
SESSION_END = time(15, 0)


def _latest_completed_candle_end(now):
    return now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)


def scan_intraday_15m_gain_agent(now=None):
    """Scan only the latest fully closed 15m candle for each NSE EQ symbol."""
    now = (now or datetime.now(IST)).astimezone(IST)
    started_at = datetime.now(IST)
    settings = get_global_settings()
    stats = {
        "enabled": settings.get("intraday_15m_gain_agent_enabled", True),
        "universe": 0, "downloaded": 0, "checked": 0,
        "matches": 0, "alerts_sent": 0, "errors": [],
        "matched_candles": [], "scanned_rows": [],
    }
    if not stats["enabled"]:
        stats["status"] = "disabled"
        save_intraday_15m_gain_scan_log(stats, started_at, datetime.now(IST), "disabled", "Agent is OFF in Global Settings.")
        return stats
    if now.weekday() >= 5 or now.time() < time(10, 46) or now.time() > time(15, 1):
        stats["status"] = "outside_schedule"
        return stats

    universe = load_nifty500()
    stats["universe"] = len(universe)
    trade_date = now.date()
    expected_end = _latest_completed_candle_end(now)
    if expected_end.time() < SESSION_END and now - expected_end > timedelta(minutes=5):
        stats["status"] = "late_scan_skipped"
        stats["errors"].append("Scan started more than five minutes after the latest 15-minute close; skipped to avoid sending stale alerts.")
        save_intraday_15m_gain_scan_log(stats, started_at, datetime.now(IST), "late_scan_skipped", stats["errors"][0])
        return stats

    minimum = float(settings["intraday_15m_gain_agent_min_pct"])
    maximum = float(settings["intraday_15m_gain_agent_max_pct"])
    gain_mode = settings["gain_mode"]
    by_symbol = {item["symbol"]: item for item in universe}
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
            for item in batch:
                stats["scanned_rows"].append({
                    "symbol": item["symbol"], "company": item.get("company", ""),
                    "status": "download_error", "detail": str(exc)[:300],
                })
            continue

        for item in batch:
            symbol = item["symbol"]
            candles = candle_map.get(symbol, [])
            completed = []
            for candle in candles:
                candle_start = candle["timestamp"].astimezone(IST)
                candle_end = candle_start + timedelta(minutes=15)
                if candle_start.date() != trade_date:
                    continue
                if candle_start.time() < SESSION_START or candle_end.time() > SESSION_END:
                    continue
                if candle_end > now:
                    continue
                if candle_end == expected_end:
                    completed.append((candle_start, candle_end, candle))
            if not completed:
                stats["scanned_rows"].append({
                    "symbol": symbol, "company": item.get("company", ""),
                    "status": "no_latest_candle",
                    "detail": f"Yahoo Finance did not return the completed candle ending {expected_end:%H:%M} IST.",
                })
                continue

            candle_start, candle_end, candle = completed[-1]
            stats["checked"] += 1
            try:
                gain = calculate_candle_gain({
                    "Open": candle["open"], "High": candle["high"],
                    "Low": candle["low"], "Close": candle["close"],
                }, gain_mode)
            except (TypeError, ValueError, KeyError) as exc:
                stats["errors"].append(f"{symbol} {candle_start:%H:%M}: invalid OHLC: {exc}")
                stats["scanned_rows"].append({
                    "symbol": symbol, "company": item.get("company", ""),
                    "status": "invalid_ohlc", "detail": str(exc),
                })
                continue

            row = {
                "symbol": symbol, "company": item.get("company", ""),
                "candle_start": candle_start.strftime("%H:%M"),
                "candle_end": candle_end.strftime("%H:%M"),
                "open": round(float(candle["open"]), 2),
                "high": round(float(candle["high"]), 2),
                "low": round(float(candle["low"]), 2),
                "close": round(float(candle["close"]), 2),
                "gain_pct": round(gain, 4),
                "gain_mode": gain_mode,
                "minimum_gain_pct": minimum,
                "maximum_gain_pct": maximum,
            }
            close_price = float(candle["close"])
            if not 150.0 <= close_price <= 3000.0:
                row.update({
                    "status": "outside_price_range",
                    "detail": "Completed 15-minute candle close is outside the ₹150–₹3,000 price range.",
                })
                stats["scanned_rows"].append(row)
                continue

            if not minimum <= gain <= maximum:
                row.update({"status": "outside_gain_range", "detail": "Completed candle gain is outside the configured range."})
                stats["scanned_rows"].append(row)
                continue

            stats["matches"] += 1
            alert_key = f"intraday_15m_gain:{trade_date.isoformat()}:{symbol}:{candle_start:%H%M}"
            alert = {
                "alert_key": alert_key, "symbol": symbol,
                "alert_type": "INTRADAY_15M_GAIN", "timeframe": "15m",
                "candle_time": candle_start.isoformat(),
                "payload": {
                    **row, "candle_start": candle_start.isoformat(timespec="minutes"),
                    "candle_end": candle_end.isoformat(timespec="minutes"),
                    "data_source": "Yahoo Finance",
                    "confirmed_at": now.isoformat(timespec="seconds"),
                },
            }
            if not claim_agent_alert(alert):
                row.update({"status": "already_alerted", "detail": "Alert already claimed or sent for this stock and candle."})
            else:
                try:
                    from telegram_alerts import send_intraday_15m_gain_alert
                    send_intraday_15m_gain_alert(alert)
                    finish_agent_alert(alert_key, "sent", "")
                    stats["alerts_sent"] += 1
                    row.update({"status": "alert_sent", "detail": "Telegram alert sent."})
                except Exception as exc:
                    finish_agent_alert(alert_key, "failed", str(exc))
                    stats["errors"].append(f"{symbol} {candle_start:%H:%M}: Telegram failed: {exc}")
                    row.update({"status": "telegram_failed", "detail": str(exc)[:300]})
            stats["matched_candles"].append(row)
            stats["scanned_rows"].append(row)

    stats["status"] = "success" if not stats["errors"] else ("partial" if stats["checked"] else "error")
    finished_at = datetime.now(IST)
    save_intraday_15m_gain_scan_log(
        stats, started_at, finished_at, stats["status"],
        f"Completed candle ending {expected_end:%H:%M} IST · gain {minimum:.2f}%–{maximum:.2f}% · {gain_mode}.",
    )
    logger.info("Intraday 15m gain agent result: %s", {
        key: value for key, value in stats.items()
        if key not in {"matched_candles", "scanned_rows"}
    })
    return stats
