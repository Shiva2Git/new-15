import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from database import init_db, save_scan
from scanner import scan_nifty500

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)

def scheduled_scan():
    if datetime.now(IST).weekday() >= 5:
        return
    try:
        rows, scanned = scan_nifty500()
        save_scan(rows, scanned, "scheduler", message="Scheduled 9:31 AM IST scan completed.")
        logger.info("Scheduled scan: %s scanned, %s selected", scanned, len(rows))
    except Exception as exc:
        logger.exception("Scheduled scan failed")
        save_scan([], 0, "scheduler", status="error", message=str(exc))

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
    _scheduler.start()
    return _scheduler
