import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from database import claim_agent_alert, finish_agent_alert, get_watchlist, remove_watchlist_symbols
from fib_strategy import normalize_candle_rows

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_opening_15m_close_break(trade_date=None):
    """Watch only dashboard-selected stocks for a close above the first 15m close."""
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Opening 15m close-break monitoring only runs for today's dashboard watchlist.")
    if now.weekday() >= 5 or now.time() < time(9, 45) or now.time() > time(10, 30):
        return {"stocks": 0, "checked": 0, "alerts_sent": 0, "removed": 0, "errors": []}

    watchlist = get_watchlist(trade_date.isoformat())
    stats = {
        "stocks": len(watchlist), "checked": 0, "alerts_sent": 0,
        "removed": 0, "errors": [], "missing_tokens": [],
    }
    if not watchlist:
        return stats

    symbols = [str(stock["symbol"]).upper() for stock in watchlist]
    token_map = get_nse_eq_token_map(symbols)
    first_start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    second_start = first_start + timedelta(minutes=15)
    third_start = first_start + timedelta(minutes=30)
    remove_symbols = []

    for stock in watchlist:
        symbol = str(stock["symbol"]).upper()
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            continue
        try:
            rows = normalize_candle_rows(get_15m_candles(symbol, token, trade_date, now), IST)
            rows = [
                row for row in rows
                if row["timestamp"].date() == trade_date
                and row["timestamp"] + timedelta(minutes=15) <= now
            ]
            by_start = {row["timestamp"]: row for row in rows}
            first = by_start.get(first_start)
            second = by_start.get(second_start)
            third = by_start.get(third_start)
            if first is None:
                continue
            stats["checked"] += 1
            first_close = float(first["close"])

            confirmation = None
            confirmation_number = None
            if second is not None and float(second["close"]) > first_close:
                confirmation, confirmation_number = second, 2
            elif third is not None and float(third["close"]) > first_close:
                confirmation, confirmation_number = third, 3

            if confirmation is not None:
                candle_time = confirmation["timestamp"]
                alert_key = f"opening_15m_close_break:{trade_date.isoformat()}:{symbol}"
                alert = {
                    "alert_key": alert_key,
                    "symbol": symbol,
                    "alert_type": "OPENING_15M_CLOSE_BREAK",
                    "timeframe": "15m",
                    "candle_time": candle_time.isoformat(),
                    "payload": {
                        "company": str(stock.get("company") or symbol),
                        "first_close": first_close,
                        "confirmation_candle_number": confirmation_number,
                        "confirmation_candle": candle_time.isoformat(timespec="minutes"),
                        "confirmation_close": float(confirmation["close"]),
                        "confirmed_at": now.isoformat(timespec="seconds"),
                    },
                }
                if claim_agent_alert(alert):
                    try:
                        import telegram_alerts
                        telegram_alerts.send_opening_15m_close_break_alert(alert)
                        finish_agent_alert(alert_key, "sent", "")
                        stats["alerts_sent"] += 1
                    except Exception as exc:
                        finish_agent_alert(alert_key, "failed", str(exc))
                        stats["errors"].append(f"{symbol}: Telegram alert failed: {exc}")
            elif now >= third_start + timedelta(minutes=15) and second is not None and third is not None:
                remove_symbols.append(symbol)
        except Exception as exc:
            logger.exception("Opening 15m close-break monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")

    if remove_symbols:
        stats["removed"] = remove_watchlist_symbols(trade_date.isoformat(), remove_symbols)
    return stats
