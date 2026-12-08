import logging
import threading
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import STATE_PAUSED
import yfinance as yf

from cloud_state import (
    acquire_scheduler_lock,
    claim_daily_buy_alert,
    finish_daily_buy_alert,
    is_configured as persistent_database_configured,
    scheduler_lock_is_healthy,
)
from database import (
    claim_pattern_scheduler_alert,
    claim_pattern_scheduler_run,
    finish_pattern_scheduler_alert,
    finish_pattern_scheduler_run,
    get_pattern_scheduler_runs,
    init_db,
    run_storage_maintenance,
)
from global_settings import get_global_settings
from scanner import TIMEFRAME_CONFIG, scan_nifty_patterns
from telegram_alerts import send_pattern_alert, send_pattern_breakout_buy_alert

IST = ZoneInfo("Asia/Kolkata")
POLL_SECONDS = 15
CANDLE_GRACE_SECONDS = 45
_PROCESS_STARTED_AT = datetime.now(IST)
_scheduler = None
_start_lock = threading.Lock()
_scheduler_owner_elsewhere = False
_market_probe_cache = {}
MARKET_PROBE_RETRY_SECONDS = 180
logger = logging.getLogger(__name__)


def scheduled_storage_maintenance():
    try:
        run_storage_maintenance(vacuum=False)
    except Exception:
        logger.exception("Storage maintenance failed")


def _session_close_times(trade_date, timeframe):
    if timeframe == "5m":
        start = datetime.combine(trade_date, time(9, 20), tzinfo=IST)
        end = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
        values = []
        current = start
        while current <= end:
            values.append(current)
            current += timedelta(minutes=5)
        return values
    if timeframe == "15m":
        start = datetime.combine(trade_date, time(9, 30), tzinfo=IST)
        end = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
        values = []
        current = start
        while current <= end:
            values.append(current)
            current += timedelta(minutes=15)
        return values
    if timeframe == "1h":
        return [
            datetime.combine(trade_date, time(hour, minute), tzinfo=IST)
            for hour, minute in ((10, 15), (11, 15), (12, 15), (13, 15), (14, 15), (15, 30))
        ]
    if timeframe == "1d":
        return [datetime.combine(trade_date, time(15, 30), tzinfo=IST)]
    raise ValueError("Unsupported scheduler timeframe.")


def get_latest_due_candle(now=None, timeframe=None, not_before=None):
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    else:
        now = now.astimezone(IST)
    if not_before is not None:
        if not_before.tzinfo is None:
            not_before = not_before.replace(tzinfo=IST)
        else:
            not_before = not_before.astimezone(IST)
    if timeframe not in {"5m", "15m", "1h", "1d"} or now.weekday() >= 5:
        return None

    grace = timedelta(seconds=CANDLE_GRACE_SECONDS)
    due = [
        close_at
        for close_at in _session_close_times(now.date(), timeframe)
        if now >= close_at + grace and (not_before is None or close_at > not_before)
    ]
    if not due:
        return None

    close_at = due[-1]
    catch_up_window = {
        "5m": timedelta(minutes=10),
        "15m": timedelta(minutes=30),
        "1h": timedelta(hours=2),
        "1d": timedelta(days=1),
    }[timeframe]
    if now - close_at > catch_up_window:
        return None
    return close_at


def _match_candle_close_time(match, timeframe, trade_date):
    """Convert the source candle-start timestamp to its NSE candle close."""
    raw_time = str(match.get("signal_time", ""))
    try:
        candle_start = datetime.fromisoformat(raw_time)
    except ValueError:
        return None
    if candle_start.tzinfo is None:
        candle_start = candle_start.replace(tzinfo=IST)
    else:
        candle_start = candle_start.astimezone(IST)

    if timeframe == "1d":
        return datetime.combine(trade_date, time(15, 30), tzinfo=IST)

    duration = {
        "5m": timedelta(minutes=5),
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
    }.get(timeframe)
    if duration is None:
        return None
    candle_close = candle_start + duration
    if timeframe == "1h":
        session_close = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
        candle_close = min(candle_close, session_close)
    return candle_close


def _market_data_available(trade_date, timeframe, now=None):
    now = now or datetime.now(IST)
    cache_key = (trade_date.isoformat(), timeframe)
    cache = _market_probe_cache.get(cache_key)
    if cache:
        available, checked_at = cache
        if available:
            return True
        if (now - checked_at).total_seconds() < MARKET_PROBE_RETRY_SECONDS:
            return False

    interval = TIMEFRAME_CONFIG[timeframe]["interval"]
    try:
        frame = yf.download(
            "^NSEI",
            start=trade_date.isoformat(),
            end=(trade_date + timedelta(days=1)).isoformat(),
            interval=interval,
            auto_adjust=False,
            prepost=False,
            progress=False,
            threads=False,
            timeout=12,
        )
        available = frame is not None and not frame.empty
    except Exception:
        available = False
        logger.exception("Could not verify current-session NIFTY data")

    _market_probe_cache[cache_key] = (available, now)
    return available


def _run_automatic_scan(timeframe, trade_date, candle_close):
    close_label = candle_close.strftime("%H:%M")
    run_key = f"{trade_date.isoformat()}|{timeframe}|{close_label}"
    if not claim_pattern_scheduler_run(
        run_key=run_key,
        timeframe=timeframe,
        trade_date=trade_date.isoformat(),
        candle_close=candle_close.isoformat(timespec="minutes"),
    ):
        return

    errors = []
    alerts_sent = 0
    alert_failures = False
    try:
        selected_interval = TIMEFRAME_CONFIG[timeframe]["interval"]
        logger.info(
            "Starting one %s scan only; market-data interval=%s",
            timeframe,
            selected_interval,
        )
        result = scan_nifty_patterns(trade_date=trade_date, timeframe=timeframe)
        # Never replay historical matches after a restart. Only alert for the
        # candle close that caused this scheduler run.
        matches = [
            match for match in result.get("matches", [])
            if _match_candle_close_time(match, timeframe, trade_date) == candle_close
        ]

        all_breakout_matches = result.get("breakout_matches", [])
        # SQLite on Community Cloud is not guaranteed to survive a container
        # restart. Use the candle history itself as a restart safety check:
        # if this stock already had a completed breakout before this process
        # started today, do not generate another BUY alert for it today.
        prior_breakout_symbols = {
            str(match.get("symbol", "")).strip().upper()
            for match in all_breakout_matches
            if (
                _match_candle_close_time(match, timeframe, trade_date) is not None
                and _match_candle_close_time(match, timeframe, trade_date) <= _PROCESS_STARTED_AT
            )
        }
        breakout_matches = [
            match
            for match in all_breakout_matches
            if (
                _match_candle_close_time(match, timeframe, trade_date) is not None
                and _PROCESS_STARTED_AT < _match_candle_close_time(match, timeframe, trade_date) <= candle_close
                and str(match.get("symbol", "")).strip().upper() not in prior_breakout_symbols
            )
        ]
        errors.extend(result.get("errors", []))

        for match in matches:
            signal_time = str(match.get("signal_time", ""))
            symbol = str(match.get("symbol", "")).strip().upper()
            alert_key = f"{timeframe}|{trade_date.isoformat()}|{symbol}|{signal_time}"
            if not claim_pattern_scheduler_alert(
                alert_key=alert_key,
                timeframe=timeframe,
                trade_date=trade_date.isoformat(),
                symbol=symbol,
                signal_time=signal_time,
            ):
                continue
            try:
                send_pattern_alert(match)
                finish_pattern_scheduler_alert(alert_key, "sent")
                alerts_sent += 1
            except Exception as exc:
                alert_failures = True
                errors.append(f"Telegram {symbol}: {exc}")
                finish_pattern_scheduler_alert(alert_key, "failed", str(exc))
                logger.exception("Automatic Telegram alert failed for %s", symbol)

        for match in breakout_matches:
            signal_time = str(match.get("signal_time", ""))
            symbol = str(match.get("symbol", "")).strip().upper()
            alert_key = f"BREAKOUT|{timeframe}|{trade_date.isoformat()}|{symbol}|{signal_time}"

            # Persistent PostgreSQL key is trade_date + symbol, shared across timeframes.
            if not claim_daily_buy_alert(
                trade_date=trade_date.isoformat(),
                symbol=symbol,
                timeframe=timeframe,
                signal_time=signal_time,
                alert_key=alert_key,
            ):
                continue

            try:
                send_pattern_breakout_buy_alert(match)
                finish_daily_buy_alert(trade_date.isoformat(), symbol, "sent")
                alerts_sent += 1
            except Exception as exc:
                # Telegram may have accepted the message before a network/process failure.
                # Mark uncertain and block another BUY alert for this stock today.
                try:
                    finish_daily_buy_alert(
                        trade_date.isoformat(),
                        symbol,
                        "uncertain",
                        f"Delivery could not be verified; duplicate blocked for today: {exc}",
                    )
                except Exception:
                    # The original 'sending' reservation also blocks another alert.
                    logger.exception("Could not update uncertain BUY delivery state for %s", symbol)
                alert_failures = True
                errors.append(f"Breakout Telegram {symbol}: delivery uncertain; suppressed for today.")
                logger.exception("Automatic breakout Telegram delivery uncertain for %s", symbol)

        all_matches = matches + breakout_matches
        status = "failed" if alert_failures else ("partial" if errors else "success")
        message = (
            f"Automatic {timeframe} scan completed at {datetime.now(IST):%H:%M:%S} IST. "
            f"{len(matches)} existing pattern match(es), "
            f"{len(breakout_matches)} breakout setup(s), {alerts_sent} Telegram alert(s)."
        )
        finish_pattern_scheduler_run(
            run_key=run_key,
            status=status,
            scanned_count=result.get("scanned", 0),
            matches=all_matches,
            alerts_sent=alerts_sent,
            message=message,
            errors=errors,
        )
        logger.info("%s", message)
    except Exception as exc:
        errors.append(str(exc))
        finish_pattern_scheduler_run(
            run_key=run_key,
            status="failed",
            scanned_count=0,
            matches=[],
            alerts_sent=alerts_sent,
            message=f"Automatic {timeframe} scan failed: {exc}",
            errors=errors,
        )
        logger.exception("Automatic %s pattern scan failed", timeframe)


def scheduler_tick():
    try:
        if not scheduler_lock_is_healthy() and not acquire_scheduler_lock():
            logger.warning("This process does not own the persistent scheduler lock; pausing its scheduler.")
            if _scheduler is not None and _scheduler.running:
                _scheduler.pause()
            return
        settings = get_global_settings()
        if not settings.get("scheduler_enabled", True):
            return
        timeframe = settings["timeframe"]
        now = datetime.now(IST)
        candle_close = get_latest_due_candle(
            now=now,
            timeframe=timeframe,
            not_before=_PROCESS_STARTED_AT,
        )
        if candle_close is None:
            return
        if not _market_data_available(now.date(), timeframe, now=now):
            return
        _run_automatic_scan(timeframe, now.date(), candle_close)
    except Exception:
        logger.exception("Automatic pattern scheduler tick failed")


def start_scheduler():
    global _scheduler, _scheduler_owner_elsewhere
    init_db()
    with _start_lock:
        if not persistent_database_configured():
            logger.error(
                "Automatic scheduler disabled: set DATABASE_URL to a persistent PostgreSQL database in Streamlit secrets."
            )
            _scheduler_owner_elsewhere = False
            return None

        if _scheduler is not None and _scheduler.running:
            if scheduler_lock_is_healthy():
                _scheduler_owner_elsewhere = False
                return _scheduler
            if not acquire_scheduler_lock():
                _scheduler_owner_elsewhere = True
                return None

        if not acquire_scheduler_lock():
            _scheduler_owner_elsewhere = True
            logger.info("Another Streamlit process owns the scheduler; this process will not start another.")
            return None

        _scheduler_owner_elsewhere = False
        if _scheduler is None:
            _scheduler = BackgroundScheduler(
                timezone=IST,
                daemon=True,
                job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 30},
            )
        if _scheduler.get_job("daily_storage_maintenance") is None:
            _scheduler.add_job(
                scheduled_storage_maintenance,
                "cron",
                day_of_week="mon-fri",
                hour=15,
                minute=35,
                id="daily_storage_maintenance",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=60,
            )
        if _scheduler.get_job("global_timeframe_pattern_scheduler") is None:
            _scheduler.add_job(
                scheduler_tick,
                "interval",
                seconds=POLL_SECONDS,
                id="global_timeframe_pattern_scheduler",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=30,
            )
        if _scheduler.state == STATE_PAUSED:
            _scheduler.resume()
            logger.info("Persistent scheduler ownership restored; scheduler resumed.")
        elif not _scheduler.running:
            _scheduler.start()
            logger.info("Global timeframe pattern scheduler started.")
    return _scheduler


def scheduler_owned_elsewhere():
    return bool(_scheduler_owner_elsewhere)


def get_scheduler_status():
    settings = get_global_settings()
    active_timeframe = settings["timeframe"]
    return {
        "running": bool(_scheduler and _scheduler.running),
        "enabled": bool(settings.get("scheduler_enabled", True)),
        "active_timeframe": active_timeframe,
        "active_interval": TIMEFRAME_CONFIG[active_timeframe]["interval"],
        "poll_seconds": POLL_SECONDS,
        "latest_runs": get_pattern_scheduler_runs(limit=10),
    }
