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
    _scheduler.add_job(
        scheduled_gapup_5m_pattern_scan,
        "cron",
        day_of_week="mon-fri",
        hour=9,
        minute="32,35,38",
        id="gapup_5m_pattern_scan",
        **common,
    )
    _scheduler.start()
    return _scheduler


def scheduled_gapup_5m_pattern_scan():
    from gapup_5m_pattern import scan_gapup_5m_patterns
    try:
        result = scan_gapup_5m_patterns()
        logger.info(
            "Gap-up 5m pattern scan: %s/%s stocks checked, %s matches, %s Telegram alerts, %s errors",
            result["scanned"], result["universe_count"], len(result["matches"]),
            result["alerts_sent"], len(result["errors"]),
        )
    except Exception:
        logger.exception("Scheduled gap-up 5m pattern scan failed")
