import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from database import init_db, run_storage_maintenance

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)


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
    _scheduler.add_job(
        scheduled_storage_maintenance,
        "cron",
        day_of_week="mon-fri",
        hour=15,
        minute=35,
        id="daily_storage_maintenance",
        **common,
    )
    _scheduler.start()
    return _scheduler
