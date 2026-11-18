import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from database import get_app_setting, init_db, save_scan
from fib_monitor import monitor_fibonacci_watchlist
from orderbook_monitor import evaluate_orderbook_alerts
from scanner import scan_nifty500
from agent_coordinator import run_three_agents

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)

def scheduled_scan():
    if datetime.now(IST).weekday() >= 5:
        return
    try:
        gain_mode = get_app_setting("opening_gain_mode", "open_close")
        rows, scanned = scan_nifty500(gain_mode=gain_mode)
        save_scan(rows, scanned, "scheduler", message=f"Scheduled 9:31 AM IST scan completed · gain method: {gain_mode}.")
        logger.info("Scheduled opening scan: %s scanned, %s selected", scanned, len(rows))
    except Exception as exc:
        logger.exception("Scheduled opening scan failed")
        save_scan([], 0, "scheduler", status="error", message=str(exc))

def scheduled_fibonacci_monitor():
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 46) <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_fibonacci_watchlist(now.date())
        logger.info("Fibonacci monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled Fibonacci monitor failed")

def scheduled_orderbook_monitor():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return
    if now.time() < time(9, 30):
        return
    try:
        result = evaluate_orderbook_alerts()
        if result.get("checked") or result.get("alerts"):
            logger.info("Live order-book scan: %s", result)
    except Exception:
        logger.exception("Scheduled live order-book scan failed")


def start_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    init_db()
    _scheduler = BackgroundScheduler(timezone=IST, daemon=True)

    _scheduler.add_job(
        scheduled_scan,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=31, timezone=IST),
        id="nifty500_opening_momentum_scan", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=300
    )

    common_options = {
        "replace_existing": True,
        "max_instances": 1,
        "coalesce": True,
        "misfire_grace_time": 300,
    }
    _scheduler.add_job(
        scheduled_fibonacci_monitor,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=46, timezone=IST),
        id="fib_monitor_first_after_open", **common_options
    )
    _scheduler.add_job(
        scheduled_fibonacci_monitor,
        CronTrigger(day_of_week="mon-fri", hour="10-14", minute="1,16,31,46", timezone=IST),
        id="fib_monitor_regular_15m", **common_options
    )
    _scheduler.add_job(
        scheduled_fibonacci_monitor,
        CronTrigger(day_of_week="mon-fri", hour=15, minute="1,16,31", timezone=IST),
        id="fib_monitor_market_close", **common_options
    )
    _scheduler.add_job(
        run_three_agents, "interval", seconds=60,
        id="three_agent_stock_intelligence_60s", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=30,
    )
    _scheduler.add_job(
        scheduled_orderbook_monitor, "interval", seconds=5,
        id="live_buy_order_pressure_5s", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=10,
    )
    _scheduler.start()
    return _scheduler
