import atexit
import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_DATABASE_URL = ""
_SCHEMA_READY = False
_SCHEMA_LOCK = threading.Lock()
_SCHEDULER_CONNECTION = None
_SCHEDULER_LOCK = threading.RLock()
_SCHEDULER_LOCK_KEY = 8_201_152_026_120_261


def configure_from_streamlit_secrets(secrets: Any) -> bool:
    """Read a remote PostgreSQL URL from Streamlit secrets without logging it."""
    global _DATABASE_URL, _SCHEMA_READY
    value = None
    try:
        value = secrets.get("DATABASE_URL") or secrets.get("PERSISTENT_DATABASE_URL")
        if not value:
            section = secrets.get("cloud_database") or secrets.get("persistent_database")
            if section:
                value = section.get("url") or section.get("database_url")
    except Exception:
        value = None

    new_database_url = str(value or "").strip()
    if new_database_url != _DATABASE_URL:
        release_scheduler_lock()
        _DATABASE_URL = new_database_url
        _SCHEMA_READY = False
    return bool(_DATABASE_URL)


def is_configured() -> bool:
    return bool(_DATABASE_URL)


def _connect():
    if not _DATABASE_URL:
        raise RuntimeError(
            "Persistent PostgreSQL is not configured. Add DATABASE_URL to Streamlit Community Cloud secrets."
        )
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("PostgreSQL driver is missing. Install psycopg[binary] from requirements.txt.") from exc
    return psycopg.connect(
        _DATABASE_URL,
        autocommit=True,
        connect_timeout=8,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
        application_name="new15-streamlit",
    )


def _ensure_schema(conn):
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if _SCHEMA_READY:
            return
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS new15_daily_buy_alerts (
                trade_date DATE NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                signal_time TEXT NOT NULL,
                alert_key TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (trade_date, symbol)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_new15_daily_buy_alerts_day_status
            ON new15_daily_buy_alerts(trade_date, status)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS new15_scheduler_heartbeat (
                lock_key BIGINT PRIMARY KEY,
                owner_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        _SCHEMA_READY = True


def _safe_close(connection):
    try:
        if connection is not None and not connection.closed:
            connection.close()
    except Exception:
        logger.exception("Could not close persistent PostgreSQL connection")


def acquire_scheduler_lock() -> bool:
    """Acquire a PostgreSQL session advisory lock; exactly one app process owns it."""
    global _SCHEDULER_CONNECTION
    with _SCHEDULER_LOCK:
        if _SCHEDULER_CONNECTION is not None:
            try:
                _SCHEDULER_CONNECTION.execute("SELECT 1")
                return True
            except Exception:
                logger.warning("Persistent scheduler lock connection was lost; reacquiring.")
                _safe_close(_SCHEDULER_CONNECTION)
                _SCHEDULER_CONNECTION = None

        connection = None
        try:
            connection = _connect()
            _ensure_schema(connection)
            row = connection.execute(
                "SELECT pg_try_advisory_lock(%s)",
                (_SCHEDULER_LOCK_KEY,),
            ).fetchone()
            if not row or not bool(row[0]):
                _safe_close(connection)
                logger.info("Another Streamlit process already owns the NEW-15 scheduler lock.")
                return False
            _SCHEDULER_CONNECTION = connection
            connection.execute(
                """
                INSERT INTO new15_scheduler_heartbeat(lock_key, owner_started_at, last_seen_at)
                VALUES (%s, NOW(), NOW())
                ON CONFLICT(lock_key) DO UPDATE SET
                    owner_started_at=EXCLUDED.owner_started_at,
                    last_seen_at=NOW()
                """,
                (_SCHEDULER_LOCK_KEY,),
            )
            logger.info("Persistent PostgreSQL scheduler lock acquired.")
            return True
        except Exception:
            _safe_close(connection)
            logger.exception("Could not acquire persistent PostgreSQL scheduler lock.")
            return False


def scheduler_lock_is_healthy() -> bool:
    """Confirm this process still owns a live advisory-lock connection."""
    global _SCHEDULER_CONNECTION
    with _SCHEDULER_LOCK:
        if _SCHEDULER_CONNECTION is None:
            return False
        try:
            _SCHEDULER_CONNECTION.execute("SELECT 1")
            _SCHEDULER_CONNECTION.execute(
                "UPDATE new15_scheduler_heartbeat SET last_seen_at=NOW() WHERE lock_key=%s",
                (_SCHEDULER_LOCK_KEY,),
            )
            return True
        except Exception:
            logger.exception("Persistent scheduler lock connection failed its health check.")
            _safe_close(_SCHEDULER_CONNECTION)
            _SCHEDULER_CONNECTION = None
            return False


def release_scheduler_lock():
    global _SCHEDULER_CONNECTION
    with _SCHEDULER_LOCK:
        connection = _SCHEDULER_CONNECTION
        _SCHEDULER_CONNECTION = None
        if connection is not None:
            try:
                connection.execute("SELECT pg_advisory_unlock(%s)", (_SCHEDULER_LOCK_KEY,))
            except Exception:
                pass
            _safe_close(connection)


def get_daily_buy_alerted_symbols(trade_date) -> set[str]:
    """Return stocks whose BUY alert is sent, in flight, or delivery-uncertain."""
    if not is_configured():
        return set()
    connection = _connect()
    try:
        _ensure_schema(connection)
        rows = connection.execute(
            """
            SELECT symbol
            FROM new15_daily_buy_alerts
            WHERE trade_date=%s AND status IN ('sending', 'sent', 'uncertain')
            """,
            (str(trade_date),),
        ).fetchall()
        return {str(row[0]).strip().upper() for row in rows}
    finally:
        _safe_close(connection)


def claim_daily_buy_alert(trade_date, symbol, timeframe, signal_time, alert_key) -> bool:
    """
    Atomically reserve at most one breakout BUY alert per symbol per trading day.
    A 'sending' or 'uncertain' reservation deliberately blocks retries to avoid
    duplicate Telegram messages when a process dies after Telegram accepted a send.
    """
    if not is_configured():
        logger.error("Breakout BUY alert blocked: persistent PostgreSQL is not configured.")
        return False

    connection = _connect()
    try:
        _ensure_schema(connection)
        row = connection.execute(
            """
            INSERT INTO new15_daily_buy_alerts
                (trade_date, symbol, timeframe, signal_time, alert_key, status, error)
            VALUES (%s, %s, %s, %s, %s, 'sending', '')
            ON CONFLICT (trade_date, symbol) DO UPDATE SET
                timeframe=EXCLUDED.timeframe,
                signal_time=EXCLUDED.signal_time,
                alert_key=EXCLUDED.alert_key,
                status='sending',
                error='',
                updated_at=NOW()
            WHERE new15_daily_buy_alerts.status NOT IN ('sending', 'sent', 'uncertain')
              AND (
                    new15_daily_buy_alerts.status <> 'failed'
                    OR new15_daily_buy_alerts.updated_at < NOW() - INTERVAL '30 seconds'
              )
            RETURNING symbol
            """,
            (
                str(trade_date),
                str(symbol).strip().upper(),
                str(timeframe),
                str(signal_time),
                str(alert_key),
            ),
        ).fetchone()
        return bool(row)
    finally:
        _safe_close(connection)


def finish_daily_buy_alert(trade_date, symbol, status, error=""):
    if not is_configured():
        return
    allowed = {"sent", "uncertain", "failed"}
    final_status = str(status).lower()
    if final_status not in allowed:
        raise ValueError("Invalid persistent BUY alert status.")
    connection = _connect()
    try:
        _ensure_schema(connection)
        connection.execute(
            """
            UPDATE new15_daily_buy_alerts
            SET status=%s, error=%s, updated_at=NOW()
            WHERE trade_date=%s AND symbol=%s
            """,
            (
                final_status,
                str(error)[:1000],
                str(trade_date),
                str(symbol).strip().upper(),
            ),
        )
    finally:
        _safe_close(connection)


atexit.register(release_scheduler_lock)
