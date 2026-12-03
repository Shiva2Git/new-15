import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from database import init_db, run_storage_maintenance
from global_settings import get_global_settings, get_enabled_pattern_scanners
from bullish_pattern_scanner import scan_bullish_patterns, get_active_pattern_timeframes
from market_fall_manipulation_scanner import scan_market_fall_patterns
from fib_monitor import monitor_fibonacci_watchlist
from opening_range_monitor import monitor_opening_range_watchlist
from bullish_reversal_monitor import monitor_bullish_reversal_watchlist
from opening_candle_breakout_monitor import monitor_opening_candle_breakout_watchlist, monitor_opening_15m_close_break

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)



def scheduled_fibonacci_monitor():
    if not get_global_settings()["strategy_2_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(9, 46) <= now.time() <= time(15, 31):
        try: monitor_fibonacci_watchlist(now.date())
        except Exception: logger.exception("Fibonacci monitor failed")


def scheduled_opening_range_monitor():
    if not get_global_settings()["strategy_1_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(9, 46) <= now.time() <= time(10, 5):
        try: monitor_opening_range_watchlist(now.date())
        except Exception: logger.exception("Opening-range monitor failed")


def scheduled_bullish_reversal_monitor():
    if not get_global_settings()["strategy_3_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() < 5 and time(10, 0) <= now.time() <= time(15, 31):
        try: monitor_bullish_reversal_watchlist(now.date())
        except Exception: logger.exception("Bullish-reversal monitor failed")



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
    if now.weekday() >= 5 or not (time(9, 15) <= now.time() <= time(15, 30)):
        return
    active = get_active_pattern_timeframes(now)
    if not active:
        return
    enabled = get_enabled_pattern_scanners()
    if not enabled["bullish"] and not enabled["market_fall"]:
        return
    selected = list(active)
    try:
        if enabled["bullish"]:
            result = scan_bullish_patterns(timeframes=selected, send_alerts=True, force_enabled=True)
            if result.get("alerts"):
                logger.info("Bullish pattern scan: %s stocks checked, %s alerts", result["scanned"], result["alerts"])
        if enabled["market_fall"]:
            result = scan_market_fall_patterns(send_alerts=True, force_enabled=True)
            if result.get("alerts"):
                logger.info("Market-fall breakout scan: %s stocks checked, %s alerts", result["scanned"], result["alerts"])
    except Exception:
        logger.exception("Enabled pattern scan failed")


def scheduled_storage_maintenance():
    try: run_storage_maintenance(vacuum=False)
    except Exception: logger.exception("Storage maintenance failed")


def start_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    init_db()
    _scheduler = BackgroundScheduler(timezone=IST, daemon=True)
    common = {"replace_existing": True, "max_instances": 1, "coalesce": True, "misfire_grace_time": 60}
    # Check every stock for the selected three-candle pattern timeframe on 5-minute scheduler ticks.
    _scheduler.add_job(scheduled_bullish_pattern_scan, "cron", day_of_week="mon-fri", minute="*/5", second=10,
                       id="bullish_pattern_scanner", **common)
    _scheduler.add_job(scheduled_opening_range_monitor, "interval", seconds=60, id="strategy_1_opening_range", **common)
    _scheduler.add_job(scheduled_fibonacci_monitor, "interval", seconds=60, id="strategy_2_fibonacci", **common)
    _scheduler.add_job(scheduled_bullish_reversal_monitor, "interval", seconds=60, id="strategy_3_bullish_reversal", **common)
    _scheduler.add_job(scheduled_opening_breakout_monitor, "interval", seconds=60, id="strategy_5_opening_breakout", **common)
    _scheduler.add_job(scheduled_storage_maintenance, "cron", day_of_week="mon-fri", hour=15, minute=35,
                       id="daily_storage_maintenance", **common)
    _scheduler.start()
    return _scheduler
