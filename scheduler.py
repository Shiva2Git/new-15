import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from database import get_app_setting, init_db, save_scan
from fib_monitor import monitor_fibonacci_watchlist
from opening_range_monitor import monitor_opening_range_watchlist
from bullish_reversal_monitor import monitor_bullish_reversal_watchlist
from box_range_monitor import monitor_box_range_watchlist
from opening_candle_breakout_monitor import monitor_opening_candle_breakout_watchlist, monitor_opening_15m_close_break
from oxion_reversal_monitor import monitor_oxion_reversals
from scanner import scan_nifty500
from global_settings import get_global_settings
from intraday_15m_gain_agent import scan_intraday_15m_gain_agent
from database import run_storage_maintenance
from agent_coordinator import run_three_agents, collect_watchlist_news
from telegram_alerts import send_agent_news_digest
from database import get_watchlist, set_app_setting

IST = ZoneInfo("Asia/Kolkata")
_scheduler = None
logger = logging.getLogger(__name__)

def scheduled_scan():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return
    try:
        settings = get_global_settings()
        opening_end = datetime.combine(now.date(), time(9, 15), tzinfo=IST) + timedelta(minutes=settings["timeframe_minutes"])
        retention_end = opening_end + timedelta(minutes=2 * settings["timeframe_minutes"])
        if now < retention_end:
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
            message=(
                f"Scheduled opening scan completed · timeframe: {settings['timeframe']} · "
                f"gain: {settings['min_gain_pct']:.2f}%–{settings['max_gain_pct']:.2f}% · "
                f"method: {settings['gain_mode']}."
            ),
        )
        set_app_setting(scan_key, "1")
        logger.info("Scheduled %s opening scan: %s scanned, %s selected", settings["timeframe"], scanned, len(rows))
    except Exception as exc:
        logger.exception("Scheduled opening scan failed")
        save_scan([], 0, "scheduler", status="error", message=str(exc))

def scheduled_news_digest():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return
    digest_key = f"news_digest_sent_{now.date().isoformat()}"
    if get_app_setting(digest_key, "0") == "1":
        return
    stocks = get_watchlist(now.date().isoformat())
    if not stocks:
        logger.info("News digest skipped: today's opening watchlist is empty.")
        return
    try:
        items = collect_watchlist_news(stocks)
        outcome = send_agent_news_digest(items)
        set_app_setting(digest_key, "1")
        logger.info("Scheduled news digest sent: %s", outcome)
    except Exception:
        logger.exception("Scheduled Telegram news digest failed")


def scheduled_fibonacci_monitor():
    if not get_global_settings()["strategy_2_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 46) <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_fibonacci_watchlist(now.date())
        logger.info("Fibonacci monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled Fibonacci monitor failed")

def scheduled_opening_range_monitor():
    if not get_global_settings()["strategy_1_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 46) <= now.time() <= time(10, 5)):
        return
    try:
        result = monitor_opening_range_watchlist(now.date())
        logger.info("Opening-range monitor completed: %s", result)
    except Exception:
        logger.exception("Opening-range monitor failed")



def scheduled_bullish_reversal_monitor():
    if not get_global_settings()["strategy_3_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(10, 0) <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_bullish_reversal_watchlist(now.date())
        logger.info("Strategy 3 bullish-reversal monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled Strategy 3 bullish-reversal monitor failed")



def scheduled_box_range_monitor():
    if not get_global_settings()["strategy_4_enabled"]:
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 46) <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_box_range_watchlist(now.date())
        logger.info("Strategy 4 box-range monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled Strategy 4 box-range monitor failed")



def scheduled_opening_candle_breakout_monitor():
    if not get_global_settings().get("strategy_5_enabled", True):
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 30) <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_opening_candle_breakout_watchlist(now.date())
        logger.info("Strategy 5 opening-candle breakout monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled Strategy 5 opening-candle breakout monitor failed")


def scheduled_opening_15m_close_break_monitor():
    now = datetime.now(IST)
    settings = get_global_settings()
    opening_end = (datetime.combine(now.date(), time(9, 15), tzinfo=IST) + timedelta(minutes=settings["timeframe_minutes"])).time()
    if now.weekday() >= 5 or not (opening_end <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_opening_15m_close_break(now.date())
        logger.info("Opening 15m close-break monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled opening 15m close-break monitor failed")


def scheduled_oxion_reversal_monitor():
    now = datetime.now(IST)
    settings = get_global_settings()
    opening_end = (datetime.combine(now.date(), time(9, 15), tzinfo=IST) + timedelta(minutes=settings["timeframe_minutes"])).time()
    if now.weekday() >= 5 or not (opening_end <= now.time() <= time(15, 31)):
        return
    try:
        result = monitor_oxion_reversals(now.date())
        logger.info("OxionAI selected-stock reversal monitor completed: %s", result)
    except Exception:
        logger.exception("Scheduled OxionAI reversal analysis failed")


def scheduled_intraday_15m_gain_agent():
    settings = get_global_settings()
    if not settings.get("intraday_15m_gain_agent_enabled", True):
        return
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(10, 46) <= now.time() <= time(15, 1)):
        return
    try:
        result = scan_intraday_15m_gain_agent(now)
        logger.info("Intraday 15m gain agent completed: %s", result)
    except Exception:
        logger.exception("Scheduled intraday 15m gain agent failed")


def scheduled_storage_maintenance():
    try:
        result = run_storage_maintenance(vacuum=False)
        logger.info("Daily storage maintenance completed: %s", result)
    except Exception:
        logger.exception("Daily storage maintenance failed")


def start_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    init_db()
    _scheduler = BackgroundScheduler(timezone=IST, daemon=True)

    _scheduler.add_job(
        scheduled_scan,
        "interval", seconds=300,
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
        scheduled_news_digest,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=36, timezone=IST),
        id="three_agent_daily_news_digest", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=600
    )

    _scheduler.add_job(
        scheduled_opening_15m_close_break_monitor, "interval", seconds=300,
        id="opening_5m_close_above_15m_close_monitor_300s", **common_options
    )
    _scheduler.add_job(
        scheduled_oxion_reversal_monitor,
        "interval", seconds=60,
        id="oxion_reversal_monitor_global_timeframe", **common_options
    )
    _scheduler.add_job(
        scheduled_opening_candle_breakout_monitor, "interval", seconds=60,
        id="opening_candle_breakout_strategy_5_60s", **common_options
    )
    _scheduler.add_job(
        scheduled_fibonacci_monitor, "interval", seconds=60,
        id="fib_monitor_every_60s", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=30,
    )
    _scheduler.add_job(
        scheduled_opening_range_monitor, "interval", seconds=60,
        id="opening_range_buy_monitor_60s", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=30,
    )

    _scheduler.add_job(
        scheduled_bullish_reversal_monitor,
        CronTrigger(day_of_week="mon-fri", hour="10-14", minute="1,16,31,46", timezone=IST),
        id="bullish_reversal_strategy_3_15m", **common_options
    )
    _scheduler.add_job(
        scheduled_bullish_reversal_monitor,
        CronTrigger(day_of_week="mon-fri", hour=15, minute="0,15,30", timezone=IST),
        id="bullish_reversal_strategy_3_close", **common_options
    )

    _scheduler.add_job(
        scheduled_box_range_monitor,
        CronTrigger(day_of_week="mon-fri", hour="9-14", minute="46,1,16,31", timezone=IST),
        id="box_range_strategy_4_15m", **common_options
    )
    _scheduler.add_job(
        scheduled_box_range_monitor,
        CronTrigger(day_of_week="mon-fri", hour=15, minute="1,16", timezone=IST),
        id="box_range_strategy_4_close", **common_options
    )

    _scheduler.add_job(
        scheduled_intraday_15m_gain_agent,
        CronTrigger(day_of_week="mon-fri", hour="10-14", minute="1,16,31,46", timezone=IST),
        id="intraday_15m_gain_agent_15m", **common_options
    )
    _scheduler.add_job(
        scheduled_intraday_15m_gain_agent,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=1, timezone=IST),
        id="intraday_15m_gain_agent_final_candle", **common_options
    )

    _scheduler.add_job(
        scheduled_storage_maintenance,
        CronTrigger(day_of_week="mon-fri", hour=15, minute=35, timezone=IST),
        id="daily_storage_maintenance", **common_options
    )

    _scheduler.add_job(
        run_three_agents, "interval", seconds=60,
        id="three_agent_stock_intelligence_60s", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=30,
    )
    _scheduler.start()
    return _scheduler
