import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from database import get_app_setting, init_db, save_scan, run_storage_maintenance
from global_settings import get_global_settings
from scanner import scan_nifty500\nfrom bullish_pattern_scanner import scan_bullish_patterns
from fib_monitor import monitor_fibonacci_watchlist
from opening_range_monitor import monitor_opening_range_watchlist
from bullish_reversal_monitor import monitor_bullish_reversal_watchlist
from box_range_monitor import monitor_box_range_watchlist
from opening_candle_breakout_monitor import monitor_opening_candle_breakout_watchlist, monitor_opening_15m_close_break

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)


def scheduled_scan():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return
    try:
        settings = get_global_settings()
        opening_end = (datetime.combine(now.date(), time(9, 15), tzinfo=IST) + timedelta(minutes=settings["timeframe_minutes"]))
        if now < opening_end:
            return
        scan_key = (
            f"global_scan_done:{now.date().isoformat()}:{settings['timeframe']}:"
            f"{settings['min_gain_pct']:.4f}:{settings['max_gain_pct']:.4f}:{settings['gain_mode']}"
        )
        if get_app_setting(scan_key, "0") == "1":
            return
        rows, scanned = scan_nifty500(
            min_gain_pct=settings["min_gain_pct"],
            max_gain_pct=settings["max_gain_pct"],
            gain_mode=settings["gain_mode"],
            timeframe=settings["timeframe"],
        )
        save_scan(
            rows, scanned, "scheduler",
            message=f"Scheduled opening scan · {settings['timeframe']} · gain {settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}%",
        )
        from database import set_app_setting
        set_app_setting(scan_key, "1")
        logger.info("Scheduled opening scan: %s scanned, %s selected", scanned, len(rows))
    except Exception:
        logger.exception("Scheduled opening scan failed")
        save_scan([], 0, "scheduler", status="error", message="Scheduled scan failed; see application logs.")


def scheduled_fibonacci_monitor():
    if not get_global_settings()["strategy_2_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(9, 46) <= now.time() <= time(15, 31):
        try:
            monitor_fibonacci_watchlist(now.date())
        except Exception:
            logger.exception("Fibonacci monitor failed")


def scheduled_opening_range_monitor():
    if not get_global_settings()["strategy_1_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(9, 46) <= now.time() <= time(10, 5):
        try:
            monitor_opening_range_watchlist(now.date())
        except Exception:
            logger.exception("Opening-range monitor failed")


def scheduled_bullish_reversal_monitor():
    if not get_global_settings()["strategy_3_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(10, 0) <= now.time() <= time(15, 31):
        try:
            monitor_bullish_reversal_watchlist(now.date())
        except Exception:
            logger.exception("Bullish-reversal monitor failed")


def scheduled_box_range_monitor():
    if not get_global_settings()["strategy_4_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(9, 46) <= now.time() <= time(15, 31):
        try:
            monitor_box_range_watchlist(now.date())
        except Exception:
            logger.exception("Box-range monitor failed")


def scheduled_opening_breakout_monitor():
    if not get_global_settings()["strategy_5_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 30) <= now.time() <= time(15, 31)):
        return
    try:
        monitor_opening_candle_breakout_watchlist(now.date())
        monitor_opening_15m_close_break(now.date())
    except Exception:
        logger.exception("Opening-candle breakout monitor failed")


def scheduled_bullish_pattern_scan():
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 15) <= now.time() <= time(15, 31)):
        return
    try:
        result = scan_bullish_patterns()
        if result.get("alerts"):
            logger.info("Bullish pattern scanner: %s symbols checked, %s Telegram alerts sent",
                        result.get("scanned", 0), result.get("alerts", 0))
    except Exception:
        logger.exception("Bullish candle pattern scan failed")


def scheduled_storage_maintenance():
    try:
        run_storage_maintenance(vacuum=False)
    except Exception:
        logger.exception("Storage maintenance failed")


def start_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    init_db()
    _scheduler = BackgroundScheduler(timezone=IST, daemon=True)
    common = {"replace_existing": True, "max_instances": 1, "coalesce": True, "misfire_grace_time": 60}
    _scheduler.add_job(scheduled_scan, "interval", minutes=1, id="nifty500_opening_scan", **common)\n    _scheduler.add_job(scheduled_bullish_pattern_scan, "interval", minutes=1, id="bullish_pattern_scanner", **common)
    _scheduler.add_job(scheduled_opening_range_monitor, "interval", seconds=60, id="strategy_1_opening_range", **common)
    _scheduler.add_job(scheduled_fibonacci_monitor, "interval", seconds=60, id="strategy_2_fibonacci", **common)
    _scheduler.add_job(scheduled_bullish_reversal_monitor, "interval", seconds=60, id="strategy_3_bullish_reversal", **common)
    _scheduler.add_job(scheduled_box_range_monitor, "interval", seconds=60, id="strategy_4_box_range", **common)
    _scheduler.add_job(scheduled_opening_breakout_monitor, "interval", seconds=60, id="strategy_5_opening_breakout", **common)
    _scheduler.add_job(
        scheduled_storage_maintenance,
        "cron", day_of_week="mon-fri", hour=15, minute=35,
        id="daily_storage_maintenance", **common,
    )
    _scheduler.start()
    return _scheduler
