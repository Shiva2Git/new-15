import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_5m_candles, get_15m_candles, get_1h_candles, get_nse_eq_token_map
from database import claim_agent_alert, finish_agent_alert, get_watchlist, remove_watchlist_symbols
from fib_strategy import normalize_candle_rows
from opening_candle_breakout_strategy import detect_opening_candle_high_breakout
from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_opening_candle_breakout_watchlist(trade_date=None):
    if not get_global_settings().get("strategy_5_enabled", True):
        return {"enabled": False, "checked": 0, "alerts_sent": 0, "errors": ["Strategy 5 is disabled in Global Settings."]}
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Opening-candle breakout live monitoring only runs for today's watchlist.")
    if now.weekday() >= 5 or now.time() < time(9, 30) or now.time() > time(15, 31):
        return {"enabled": True, "checked": 0, "alerts_sent": 0, "errors": []}
    watchlist = get_watchlist(trade_date.isoformat())
    stats = {"stocks": len(watchlist), "checked": 0, "alerts_sent": 0, "errors": [], "missing_tokens": []}
    if not watchlist:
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
            rows_5m = normalize_candle_rows(get_5m_candles(symbol, token, now), IST)
            rows_15m = normalize_candle_rows(get_15m_candles(symbol, token, trade_date, now), IST)
            rows_1h = normalize_candle_rows(get_1h_candles(symbol, token, now), IST)
            stats["checked"] += 1
            signals = []
            signal_15m = detect_opening_candle_high_breakout(
                rows_15m, 15, now=now, trade_date=trade_date, confirmation_candles=rows_5m
            )
            signal_1h = detect_opening_candle_high_breakout(
                rows_1h, 60, now=now, trade_date=trade_date, confirmation_candles=rows_5m
            )
            if signal_15m:
                signals.append(signal_15m)
            if signal_1h:
                signals.append(signal_1h)
            for signal in signals:
                breakout_time = signal["breakout_candle_time"]
                if now - (breakout_time + timedelta(minutes=5)) > timedelta(minutes=20):
                    continue
                timeframe = signal["timeframe"]
                alert_key = f"opening_candle_high_breakout:{timeframe}:{trade_date.isoformat()}:{symbol}"
                alert = {
                    "alert_key": alert_key, "symbol": symbol,
                    "alert_type": "OPENING_CANDLE_HIGH_BREAKOUT", "timeframe": timeframe,
                    "candle_time": breakout_time.isoformat(),
                    "payload": {
                        "company": str(stock.get("company") or symbol),
                        **{key: value.isoformat() if isinstance(value, datetime) else value for key, value in signal.items()},
                        "confirmed_at": now.isoformat(timespec="seconds"),
                    },
                }
                if not claim_agent_alert(alert):
                    continue
                try:
                    import telegram_alerts
                    telegram_alerts.send_opening_candle_breakout_alert(alert)
                    finish_agent_alert(alert_key, "sent", "")
                    stats["alerts_sent"] += 1
                except Exception as exc:
                    finish_agent_alert(alert_key, "failed", str(exc))
                    stats["errors"].append(f"{symbol} {timeframe}: Telegram alert failed: {exc}")
        except Exception as exc:
            logger.exception("Opening-candle breakout monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")
    return stats


def monitor_opening_15m_close_break(trade_date=None):
    """Monitor the selected reference timeframe using completed 5m candles."""
    from opening_close_break_replay import aggregate_5m_candles

    settings = get_global_settings()
    timeframe = str(settings.get("timeframe", "15m")).lower()
    timeframe_minutes = {"5m": 5, "15m": 15, "1h": 60}.get(timeframe)
    if timeframe_minutes is None:
        raise ValueError(f"Unsupported opening reference timeframe: {timeframe}")

    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Opening close-break monitoring only runs for today's dashboard watchlist.")
    first_start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    first_end = first_start + timedelta(minutes=timeframe_minutes)
    if now.weekday() >= 5 or now < first_end or now.time() > time(15, 31):
        return {"timeframe": timeframe, "stocks": 0, "checked": 0, "alerts_sent": 0, "removed": 0, "errors": []}

    watchlist = get_watchlist(trade_date.isoformat())
    stats = {
        "timeframe": timeframe, "stocks": len(watchlist), "checked": 0,
        "alerts_sent": 0, "removed": 0, "errors": [], "missing_tokens": [],
    }
    if not watchlist:
        return stats

    symbols = [str(stock["symbol"]).upper() for stock in watchlist]
    token_map = get_nse_eq_token_map(symbols)
    remove_symbols = []

    for stock in watchlist:
        symbol = str(stock["symbol"]).upper()
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            continue
        try:
            rows_5m = normalize_candle_rows(get_5m_candles(symbol, token, now), IST)
            completed_5m = [
                row for row in rows_5m
                if row["timestamp"].date() == trade_date
                and row["timestamp"] >= first_end
                and row["timestamp"] + timedelta(minutes=5) <= now
            ]
            reference_bars = aggregate_5m_candles(
                rows_5m, timeframe_minutes, as_of=now, trade_date=trade_date
            )
            by_start = {row["timestamp"]: row for row in reference_bars}
            first = by_start.get(first_start)
            if first is None:
                continue
            stats["checked"] += 1
            first_close = float(first["close"])

            # BUY confirmation always remains a completed 5m close above the
            # selected opening reference candle's close.
            for candle in completed_5m:
                if float(candle["close"]) <= first_close:
                    continue
                candle_time = candle["timestamp"]
                alert_key = (
                    f"opening_5m_close_above_15m_close:{trade_date.isoformat()}:{symbol}"
                    if timeframe == "15m"
                    else f"opening_5m_close_above_reference:{timeframe}:{trade_date.isoformat()}:{symbol}"
                )
                alert = {
                    "alert_key": alert_key,
                    "symbol": symbol,
                    "alert_type": "OPENING_5M_CLOSE_ABOVE_REFERENCE_CLOSE",
                    "timeframe": timeframe,
                    "candle_time": candle_time.isoformat(),
                    "payload": {
                        "company": str(stock.get("company") or symbol),
                        "reference_timeframe": timeframe,
                        "reference_timeframe_minutes": timeframe_minutes,
                        "first_reference_close": first_close,
                        "confirmation_close": float(candle["close"]),
                        "confirmation_candle": candle_time.isoformat(timespec="minutes"),
                        "confirmation_timeframe": "5m",
                        "confirmed_at": now.isoformat(timespec="seconds"),
                    },
                }
                if claim_agent_alert(alert):
                    try:
                        import telegram_alerts
                        telegram_alerts.send_opening_5m_close_break_alert(alert)
                        finish_agent_alert(alert_key, "sent", "")
                        stats["alerts_sent"] += 1
                    except Exception as exc:
                        finish_agent_alert(alert_key, "failed", str(exc))
                        stats["errors"].append(f"{symbol}: Telegram alert failed: {exc}")
                break

            second_start = first_end
            third_start = first_end + timedelta(minutes=timeframe_minutes)
            second = by_start.get(second_start)
            third = by_start.get(third_start)
            third_end = third_start + timedelta(minutes=timeframe_minutes)
            if (
                now >= third_end and second is not None and third is not None
                and float(second["close"]) <= first_close
                and float(third["close"]) <= first_close
            ):
                remove_symbols.append(symbol)
        except Exception as exc:
            logger.exception("Opening %s close-break monitor failed for %s", timeframe, symbol)
            stats["errors"].append(f"{symbol}: {exc}")

    if remove_symbols:
        stats["removed"] = remove_watchlist_symbols(trade_date.isoformat(), remove_symbols)
    return stats
