import sqlite3
import threading
try:
    import fcntl
except ImportError:
    fcntl = None
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

DB_PATH = Path(__file__).resolve().parent / "data" / "market_watch.db"
_DB_INITIALIZED = False
_DB_INIT_LOCK = threading.Lock()
_SCHEDULER_FILE_LOCK = None
_SCHEDULER_FILE_LOCK_GUARD = threading.Lock()

@contextmanager
def connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=30000")
        yield conn
        conn.commit()
    finally:
        conn.close()


def acquire_scheduler_process_lock():
    """Hold one OS file lock per shared Community Cloud app filesystem."""
    global _SCHEDULER_FILE_LOCK
    if fcntl is None:
        return False
    with _SCHEDULER_FILE_LOCK_GUARD:
        if _SCHEDULER_FILE_LOCK is not None:
            return True
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        handle = open(DB_PATH.parent / "scheduler.lock", "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            handle.close()
            return False
        _SCHEDULER_FILE_LOCK = handle
        return True


def scheduler_process_lock_is_held():
    return _SCHEDULER_FILE_LOCK is not None


def release_scheduler_process_lock():
    global _SCHEDULER_FILE_LOCK
    with _SCHEDULER_FILE_LOCK_GUARD:
        handle = _SCHEDULER_FILE_LOCK
        _SCHEDULER_FILE_LOCK = None
        if handle is not None:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()


def _ensure_columns(conn, table_name, migrations):
    columns = {
        row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    for column, definition in migrations.items():
        if column in columns:
            continue
        try:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column} {definition}")
            columns.add(column)
        except sqlite3.OperationalError as exc:
            refreshed = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
            }
            if column in refreshed and "duplicate column name" in str(exc).lower():
                columns = refreshed
                continue
            raise
    return columns


def _initialize_database_schema():
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                company TEXT,
                candle_time TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume INTEGER NOT NULL DEFAULT 0,
                gain_pct REAL NOT NULL,
                fetched_at TEXT NOT NULL,
                source TEXT NOT NULL,
                UNIQUE(trade_date, symbol)
            )
        """)

        migrations = {
            "gain_mode": "TEXT NOT NULL DEFAULT 'open_close'",
            "analysis_timeframe": "TEXT NOT NULL DEFAULT '15m'",
            "min_gain_pct": "REAL NOT NULL DEFAULT 3.0",
            "max_gain_pct": "REAL NOT NULL DEFAULT 9.0",
        }
        columns = _ensure_columns(conn, "daily_watchlist", migrations)

        verified_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(daily_watchlist)").fetchall()
        }
        missing_columns = set(migrations) - verified_columns
        if missing_columns:
            raise RuntimeError(
                "Could not migrate daily_watchlist schema: " + ", ".join(sorted(missing_columns))
            )

        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS fib_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                company TEXT,
                candle_time TEXT NOT NULL,
                fib_ratio REAL NOT NULL,
                fib_price REAL NOT NULL,
                signal_price REAL NOT NULL,
                candle_open REAL NOT NULL,
                candle_high REAL NOT NULL,
                candle_low REAL NOT NULL,
                candle_close REAL NOT NULL,
                volume INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(trade_date, symbol, candle_time, fib_ratio)
            )
        """)

        _ensure_columns(conn, "fib_alerts", {
            "sweep_time": "TEXT",
            "sweep_low": "REAL",
            "sweep_close": "REAL",
            "swept_levels": "TEXT NOT NULL DEFAULT ''",
            "telegram_message_id": "TEXT NOT NULL DEFAULT ''",
            "telegram_chat_id": "TEXT NOT NULL DEFAULT ''",
        })

        conn.execute("""
            CREATE TABLE IF NOT EXISTS orderbook_watchlist (symbol TEXT PRIMARY KEY, company TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orderbook_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, observed_at TEXT NOT NULL, ltp REAL NOT NULL, bids_json TEXT NOT NULL, near_bid_qty INTEGER NOT NULL, near_bid_orders INTEGER NOT NULL, above_bid_qty INTEGER NOT NULL)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_orderbook_snapshots_symbol_time ON orderbook_snapshots(symbol, observed_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orderbook_alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, ltp REAL NOT NULL, near_bid_qty INTEGER NOT NULL, near_bid_orders INTEGER NOT NULL, above_bid_qty INTEGER NOT NULL, details_json TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_setup_state (
                symbol TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_results (
                symbol TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                company TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                news_json TEXT NOT NULL,
                volume_json TEXT NOT NULL,
                entry_json TEXT NOT NULL,
                decision TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agent_alerts (
                alert_key TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                candle_time TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_alerts_symbol_time ON agent_alerts(symbol, created_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ai_reversal_reviews (
                review_key TEXT PRIMARY KEY,
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                review_time TEXT NOT NULL,
                candle_time TEXT NOT NULL DEFAULT '',
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                decision TEXT NOT NULL DEFAULT '',
                confidence REAL,
                rationale TEXT NOT NULL DEFAULT '',
                validation_reason TEXT NOT NULL DEFAULT '',
                telegram_status TEXT NOT NULL DEFAULT '',
                telegram_error TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_reversal_reviews_date_time ON ai_reversal_reviews(trade_date, review_time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_reversal_reviews_symbol ON ai_reversal_reviews(symbol, candle_time)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS historical_15m_candles (
                symbol TEXT NOT NULL,
                candle_time TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'Angel One SmartAPI',
                saved_at TEXT NOT NULL,
                PRIMARY KEY(symbol, candle_time)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_historical_15m_symbol_time ON historical_15m_candles(symbol, candle_time)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS historical_5m_candles (
                symbol TEXT NOT NULL, candle_time TEXT NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                close REAL NOT NULL, volume INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL, saved_at TEXT NOT NULL,
                PRIMARY KEY(symbol, candle_time, source)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_historical_5m_symbol_time ON historical_5m_candles(symbol, candle_time, source)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS historical_1h_candles (
                symbol TEXT NOT NULL, candle_time TEXT NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                close REAL NOT NULL, volume INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL, saved_at TEXT NOT NULL,
                PRIMARY KEY(symbol, candle_time, source)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_historical_1h_symbol_time ON historical_1h_candles(symbol, candle_time, source)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS historical_download_jobs (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                symbols_json TEXT NOT NULL,
                next_symbol_index INTEGER NOT NULL DEFAULT 0,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                total_saved INTEGER NOT NULL DEFAULT 0,
                completed_chunks INTEGER NOT NULL DEFAULT 0,
                failed_chunks INTEGER NOT NULL DEFAULT 0,
                errors_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'running',
                updated_at TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS intraday_15m_gain_scan_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                status TEXT NOT NULL,
                universe_count INTEGER NOT NULL DEFAULT 0,
                downloaded_symbols INTEGER NOT NULL DEFAULT 0,
                candles_checked INTEGER NOT NULL DEFAULT 0,
                matches_count INTEGER NOT NULL DEFAULT 0,
                alerts_sent INTEGER NOT NULL DEFAULT 0,
                errors_count INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                matches_json TEXT NOT NULL DEFAULT '[]',
                errors_json TEXT NOT NULL DEFAULT '[]'
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_intraday_gain_logs_date ON intraday_15m_gain_scan_logs(trade_date, started_at)")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS pattern_reference_state (
                symbol TEXT NOT NULL, timeframe TEXT NOT NULL, trade_date TEXT NOT NULL,
                candle_time TEXT NOT NULL, candle_open REAL NOT NULL, candle_high REAL NOT NULL,
                candle_low REAL NOT NULL, candle_close REAL NOT NULL,
                candle_volume INTEGER NOT NULL DEFAULT 0, last_5m_candle_time TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL, PRIMARY KEY(symbol,timeframe,trade_date)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pattern_reference_state_date ON pattern_reference_state(trade_date,timeframe)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS gapup_5m_pattern_alerts (
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                company TEXT NOT NULL DEFAULT '',
                signal_time TEXT NOT NULL,
                pattern_type TEXT NOT NULL,
                previous_close REAL NOT NULL,
                gap_open REAL NOT NULL,
                candle1_json TEXT NOT NULL,
                candle2_json TEXT NOT NULL,
                candle3_json TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(trade_date, symbol)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                source TEXT NOT NULL,
                scanned_count INTEGER NOT NULL DEFAULT 0,
                selected_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                message TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS pattern_scheduler_runs (
                run_key TEXT PRIMARY KEY,
                timeframe TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                candle_close TEXT NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                updated_at TEXT NOT NULL,
                scanned_count INTEGER NOT NULL DEFAULT 0,
                matches_count INTEGER NOT NULL DEFAULT 0,
                alerts_sent INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                matches_json TEXT NOT NULL DEFAULT '[]',
                errors_json TEXT NOT NULL DEFAULT '[]'
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_pattern_scheduler_runs_time
            ON pattern_scheduler_runs(trade_date, started_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pattern_scheduler_alerts (
                alert_key TEXT PRIMARY KEY,
                timeframe TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                signal_time TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pattern_breakout_daily_alerts (
                trade_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                signal_time TEXT NOT NULL,
                alert_key TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (trade_date, symbol)
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_pattern_breakout_daily_alerts_status
            ON pattern_breakout_daily_alerts(trade_date, status)
        """)



def init_db():
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_INIT_LOCK:
        if _DB_INITIALIZED:
            return
        _initialize_database_schema()
        _DB_INITIALIZED = True


def save_scan(rows, scanned_count, source, status="success", message="", trade_date=None):
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    trade_date = trade_date or now_dt.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if isinstance(trade_date, date):
        trade_date = trade_date.isoformat()
    trade_date = str(trade_date)
    with connection() as conn:
        if status == "success":
            conn.execute("DELETE FROM daily_watchlist WHERE trade_date = ?", (trade_date,))
        for row in rows:
            conn.execute("""
                INSERT INTO daily_watchlist
                (trade_date, symbol, company, candle_time, open, high, low, close,
                 volume, gain_pct, gain_mode, analysis_timeframe, min_gain_pct, max_gain_pct, fetched_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, symbol) DO UPDATE SET
                    company=excluded.company, candle_time=excluded.candle_time,
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume,
                    gain_pct=excluded.gain_pct, gain_mode=excluded.gain_mode,
                    analysis_timeframe=excluded.analysis_timeframe,
                    min_gain_pct=excluded.min_gain_pct, max_gain_pct=excluded.max_gain_pct,
                    fetched_at=excluded.fetched_at, source=excluded.source
            """, (
                trade_date, row["symbol"], row.get("company", ""), row["candle_time"],
                row["open"], row["high"], row["low"], row["close"],
                int(row.get("volume", 0)), row["gain_pct"], row.get("gain_mode", "open_close"),
                row.get("analysis_timeframe", "15m"), float(row.get("min_gain_pct", 3.0)),
                float(row.get("max_gain_pct", 9.0)), now, source
            ))
        conn.execute("""
            INSERT INTO scan_runs
            (trade_date, started_at, finished_at, source, scanned_count,
             selected_count, status, message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (trade_date, now, now, source, int(scanned_count), len(rows), status, message))

def get_watchlist(trade_date=None):
    init_db()
    trade_date = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        rows = conn.execute("""
            SELECT * FROM daily_watchlist
            WHERE trade_date = ?
            ORDER BY gain_pct DESC
        """, (trade_date,)).fetchall()
    defaults = {
        "gain_mode": "open_close",
        "analysis_timeframe": "15m",
        "min_gain_pct": 3.0,
        "max_gain_pct": 9.0,
    }
    compatible_rows = []
    for row in rows:
        item = dict(row)
        for key, value in defaults.items():
            item.setdefault(key, value)
        compatible_rows.append(item)
    return compatible_rows

def remove_watchlist_symbols(trade_date, symbols):
    """Remove failed opening-confirmation symbols so downstream AI jobs skip them."""
    unique = list(dict.fromkeys(str(symbol).strip().upper() for symbol in (symbols or []) if str(symbol).strip()))
    if not unique:
        return 0
    placeholders = ",".join("?" for _ in unique)
    with connection() as conn:
        cursor = conn.execute(
            f"DELETE FROM daily_watchlist WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})",
            [str(trade_date), *unique],
        )
        return int(cursor.rowcount)


def get_scan_history(limit=20):
    with connection() as conn:
        return conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()

def get_available_dates():
    with connection() as conn:
        return [r["trade_date"] for r in conn.execute(
            "SELECT DISTINCT trade_date FROM daily_watchlist ORDER BY trade_date DESC"
        ).fetchall()]

def claim_fib_alert(alert, stale_after_minutes=10):
    now = datetime.now(IST).isoformat(timespec="seconds")
    trade_date = str(alert["trade_date"])
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("""
            SELECT status, updated_at FROM fib_alerts
            WHERE trade_date = ? AND symbol = ? AND candle_time = ? AND fib_ratio = ?
        """, (trade_date, alert["symbol"], alert["candle_time"], float(alert["fib_ratio"]))).fetchone()
        if existing and existing["status"] == "sent":
            return False
        if existing and existing["status"] == "sending":
            try:
                updated = datetime.fromisoformat(existing["updated_at"])
                if (datetime.now(IST) - updated).total_seconds() < stale_after_minutes * 60:
                    return False
            except ValueError:
                pass
        conn.execute("""
            INSERT INTO fib_alerts (
                trade_date, symbol, company, candle_time, fib_ratio, fib_price,
                signal_price, candle_open, candle_high, candle_low, candle_close,
                volume, status, error, created_at, updated_at,
                sweep_time, sweep_low, sweep_close, swept_levels,
                telegram_message_id, telegram_chat_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sending', '', ?, ?, ?, ?, ?, ?, '', '')
            ON CONFLICT(trade_date, symbol, candle_time, fib_ratio) DO UPDATE SET
                company=excluded.company,
                fib_price=excluded.fib_price,
                signal_price=excluded.signal_price,
                candle_open=excluded.candle_open,
                candle_high=excluded.candle_high,
                candle_low=excluded.candle_low,
                candle_close=excluded.candle_close,
                volume=excluded.volume,
                sweep_time=excluded.sweep_time,
                sweep_low=excluded.sweep_low,
                sweep_close=excluded.sweep_close,
                swept_levels=excluded.swept_levels,
                telegram_message_id='',
                telegram_chat_id='',
                status='sending',
                error='',
                updated_at=excluded.updated_at
        """, (
            trade_date, alert["symbol"], alert.get("company", ""), alert["candle_time"],
            float(alert["fib_ratio"]), float(alert["fib_price"]), float(alert["signal_price"]),
            float(alert["candle_open"]), float(alert["candle_high"]), float(alert["candle_low"]),
            float(alert["candle_close"]), int(alert.get("volume", 0)), now, now,
            alert.get("sweep_time", ""), alert.get("sweep_low"), alert.get("sweep_close"),
            alert.get("swept_levels", "")
        ))
        return True

def finish_fib_alert(trade_date, symbol, candle_time, fib_ratio, status, error="", message_id="", chat_id=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            UPDATE fib_alerts
            SET status = ?, error = ?, telegram_message_id = ?, telegram_chat_id = ?, updated_at = ?
            WHERE trade_date = ? AND symbol = ? AND candle_time = ? AND fib_ratio = ?
        """, (status, str(error)[:1000], str(message_id or ""), str(chat_id or ""), now,
              str(trade_date), symbol, str(candle_time), float(fib_ratio)))

def get_fib_alerts(trade_date=None, limit=100):
    trade_date = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        return conn.execute("""
            SELECT * FROM fib_alerts
            WHERE trade_date = ?
            ORDER BY candle_time DESC, fib_ratio DESC
            LIMIT ?
        """, (str(trade_date), int(limit))).fetchall()


def get_orderbook_watchlist():
    with connection() as conn:
        return conn.execute("SELECT symbol, company FROM orderbook_watchlist WHERE enabled=1 ORDER BY symbol").fetchall()


def set_orderbook_watchlist(symbols, companies=None):
    companies = companies or {}
    unique = list(dict.fromkeys(str(x).strip().upper() for x in symbols if str(x).strip()))
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE orderbook_watchlist SET enabled=0, updated_at=?", (now,))
        for symbol in unique:
            conn.execute("INSERT INTO orderbook_watchlist(symbol,company,enabled,updated_at) VALUES(?,?,1,?) ON CONFLICT(symbol) DO UPDATE SET company=excluded.company, enabled=1, updated_at=excluded.updated_at", (symbol, str(companies.get(symbol, "")), now))


def save_orderbook_snapshot(row, ltp, near_qty, near_orders, above_qty):
    import json
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("INSERT INTO orderbook_snapshots(symbol,observed_at,ltp,bids_json,near_bid_qty,near_bid_orders,above_bid_qty) VALUES(?,?,?,?,?,?,?)", (row["symbol"], now, float(ltp), json.dumps(row.get("bids", [])), int(near_qty), int(near_orders), int(above_qty)))
        conn.execute("DELETE FROM orderbook_snapshots WHERE observed_at < ?", ((datetime.now(IST).replace(hour=0,minute=0,second=0,microsecond=0)).isoformat(),))


def claim_orderbook_alert(alert, cooldown_seconds=300):
    import json
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = conn.execute("SELECT created_at FROM orderbook_alerts WHERE symbol=? ORDER BY id DESC LIMIT 1", (alert["symbol"],)).fetchone()
        if latest:
            try:
                if (now_dt-datetime.fromisoformat(latest["created_at"])).total_seconds() < cooldown_seconds:
                    return False
            except ValueError:
                pass
        conn.execute("INSERT INTO orderbook_alerts(symbol,ltp,near_bid_qty,near_bid_orders,above_bid_qty,details_json,status,error,created_at,updated_at) VALUES(?,?,?,?,?,?,'sending','',?,?)", (alert["symbol"], float(alert["ltp"]), int(alert["below_qty"]), int(alert["below_orders"]), int(alert["above_qty"]), json.dumps({"signal_type": alert.get("signal_type", ""), "below_levels": alert.get("below_levels", []), "above_levels": alert.get("above_levels", [])}), now, now))
        return True


def finish_orderbook_alert(symbol, status, error=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("UPDATE orderbook_alerts SET status=?,error=?,updated_at=? WHERE id=(SELECT id FROM orderbook_alerts WHERE symbol=? ORDER BY id DESC LIMIT 1)", (status, str(error)[:1000], now, symbol))


def get_orderbook_alerts(limit=50):
    with connection() as conn:
        return conn.execute("SELECT symbol,ltp,near_bid_qty,near_bid_orders,above_bid_qty,status,error,created_at FROM orderbook_alerts ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()

def save_agent_result(result):
    import json
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            INSERT INTO agent_results(symbol,trade_date,company,updated_at,news_json,volume_json,entry_json,decision,confidence)
            VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(symbol) DO UPDATE SET
                trade_date=excluded.trade_date, company=excluded.company,
                updated_at=excluded.updated_at, news_json=excluded.news_json,
                volume_json=excluded.volume_json, entry_json=excluded.entry_json,
                decision=excluded.decision, confidence=excluded.confidence
        """, (
            result["symbol"], result["trade_date"], result.get("company", ""), now,
            json.dumps(result.get("news", {}), ensure_ascii=False),
            json.dumps(result.get("volume", {}), ensure_ascii=False),
            json.dumps(result.get("entry", {}), ensure_ascii=False),
            result.get("decision", "WAIT"), float(result.get("confidence", 0))
        ))

def get_agent_results(trade_date=None):
    import json
    trade_date = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        rows = conn.execute("SELECT * FROM agent_results WHERE trade_date=? ORDER BY confidence DESC, symbol", (str(trade_date),)).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        for key in ("news_json", "volume_json", "entry_json"):
            try:
                item[key.replace("_json", "")] = json.loads(item.pop(key) or "{}")
            except (TypeError, ValueError):
                item[key.replace("_json", "")] = {}
        output.append(item)
    return output

def claim_agent_alert(alert, stale_after_minutes=10):
    import json
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT status, updated_at FROM agent_alerts WHERE alert_key=?",
            (alert["alert_key"],)
        ).fetchone()
        if existing and existing["status"] == "sent":
            return False
        if existing and existing["status"] == "sending":
            try:
                age = (now_dt - datetime.fromisoformat(existing["updated_at"])).total_seconds()
                if age < stale_after_minutes * 60:
                    return False
            except (TypeError, ValueError):
                pass
        conn.execute("""
            INSERT INTO agent_alerts
            (alert_key,symbol,alert_type,timeframe,candle_time,payload_json,status,error,created_at,updated_at)
            VALUES(?,?,?,?,?,?,'sending','',?,?)
            ON CONFLICT(alert_key) DO UPDATE SET
                payload_json=excluded.payload_json,
                status='sending', error='', updated_at=excluded.updated_at
        """, (
            alert["alert_key"], alert["symbol"], alert["alert_type"],
            alert.get("timeframe", "5m"), alert["candle_time"],
            json.dumps(alert.get("payload", {}), ensure_ascii=False), now, now
        ))
        return True

def finish_agent_alert(alert_key, status, error=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("UPDATE agent_alerts SET status=?,error=?,updated_at=? WHERE alert_key=?",
                     (status, str(error)[:1000], now, alert_key))

def get_agent_alerts(limit=100):
    import json
    with connection() as conn:
        rows = conn.execute("SELECT * FROM agent_alerts ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item.pop("payload_json") or "{}")
        except (TypeError, ValueError):
            item["payload"] = {}
        result.append(item)
    return result



def save_intraday_15m_gain_scan_log(stats, started_at, finished_at, status="success", message=""):
    import json
    started = started_at.isoformat(timespec="seconds") if hasattr(started_at, "isoformat") else str(started_at)
    finished = finished_at.isoformat(timespec="seconds") if hasattr(finished_at, "isoformat") else str(finished_at)
    trade_date = str(started[:10])
    matches = list(stats.get("scanned_rows", []))[:600]
    errors = [str(item)[:500] for item in stats.get("errors", [])[:50]]
    with connection() as conn:
        conn.execute("""
            INSERT INTO intraday_15m_gain_scan_logs
            (trade_date, started_at, finished_at, status, universe_count,
             downloaded_symbols, candles_checked, matches_count, alerts_sent,
             errors_count, message, matches_json, errors_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            trade_date, started, finished, str(status),
            int(stats.get("universe", 0)), int(stats.get("downloaded", 0)),
            int(stats.get("checked", 0)), int(stats.get("matches", 0)),
            int(stats.get("alerts_sent", 0)), len(stats.get("errors", [])),
            str(message)[:1000],
            json.dumps(matches, ensure_ascii=False, default=str, separators=(",", ":")),
            json.dumps(errors, ensure_ascii=False),
        ))


def get_intraday_15m_gain_scan_logs(trade_date=None, limit=200):
    import json
    query = "SELECT * FROM intraday_15m_gain_scan_logs"
    params = []
    if trade_date:
        query += " WHERE trade_date=?"
        params.append(str(trade_date))
    query += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(int(limit), 1000)))
    with connection() as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        for source, target in (("matches_json", "matches"), ("errors_json", "errors")):
            try:
                item[target] = json.loads(item.pop(source) or "[]")
            except (TypeError, ValueError):
                item[target] = []
        result.append(item)
    return result



def get_storage_report():
    init_db()
    with sqlite3.connect(DB_PATH, timeout=30) as conn:
        page_count = conn.execute("PRAGMA page_count").fetchone()[0]
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        free_pages = conn.execute("PRAGMA freelist_count").fetchone()[0]
        tables = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """).fetchall()
        counts = {}
        for (table_name,) in tables:
            safe_name = str(table_name).replace('"', '""')
            counts[table_name] = int(conn.execute(f'SELECT COUNT(*) FROM "{safe_name}"').fetchone()[0])
    files = {}
    for suffix, path in (("database", DB_PATH), ("wal", Path(str(DB_PATH) + "-wal")), ("shared_memory", Path(str(DB_PATH) + "-shm"))):
        files[suffix] = path.stat().st_size if path.exists() else 0
    return {
        "database_path": str(DB_PATH),
        "file_sizes": files,
        "total_bytes": sum(files.values()),
        "page_count": int(page_count),
        "page_size": int(page_size),
        "free_pages": int(free_pages),
        "reclaimable_bytes": int(free_pages * page_size),
        "table_rows": counts,
    }


def run_storage_maintenance(vacuum=False):
    """Trim only transient operational history; preserve all candle/backtest and trade records."""
    now = datetime.now(IST)
    with connection() as conn:
        snapshots = conn.execute(
            "DELETE FROM orderbook_snapshots WHERE observed_at < ?",
            ((now - timedelta(days=2)).isoformat(timespec="seconds"),),
        ).rowcount
        old_orderbook_alerts = conn.execute(
            "DELETE FROM orderbook_alerts WHERE created_at < ?",
            ((now - timedelta(days=90)).isoformat(timespec="seconds"),),
        ).rowcount
        old_scan_runs = conn.execute(
            "DELETE FROM scan_runs WHERE trade_date < ?",
            ((now.date() - timedelta(days=30)).isoformat(),),
        ).rowcount
        old_agent_scan_logs = conn.execute(
            "DELETE FROM intraday_15m_gain_scan_logs WHERE trade_date < ?",
            ((now.date() - timedelta(days=7)).isoformat(),),
        ).rowcount
        conn.execute("DELETE FROM agent_setup_state WHERE trade_date < ?", ((now.date() - timedelta(days=2)).isoformat(),))
        conn.execute("PRAGMA optimize")
    with sqlite3.connect(DB_PATH, timeout=30) as conn:
        checkpoint = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if vacuum:
            conn.execute("VACUUM")
    return {
        "orderbook_snapshots_removed": int(snapshots),
        "orderbook_alerts_removed": int(old_orderbook_alerts),
        "scan_runs_removed": int(old_scan_runs),
        "agent_scan_logs_removed": int(old_agent_scan_logs),
        "vacuumed": bool(vacuum),
        "wal_checkpoint": list(checkpoint) if checkpoint else None,
    }


def save_ai_reversal_review(review):
    import json
    now = datetime.now(IST).isoformat(timespec="seconds")
    trade_date = str(review.get("trade_date") or now[:10])
    symbol = str(review.get("symbol") or "UNKNOWN").strip().upper()
    candle_time = str(review.get("candle_time") or "")
    provider = str(review.get("provider") or "")
    review_key = str(review.get("review_key") or f"{trade_date}|{symbol}|{candle_time or 'pending'}|{provider}")
    payload = review.get("payload", {})
    with connection() as conn:
        conn.execute("""
            INSERT INTO ai_reversal_reviews
            (review_key,trade_date,symbol,review_time,candle_time,provider,model,status,decision,
             confidence,rationale,validation_reason,telegram_status,telegram_error,payload_json,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(review_key) DO UPDATE SET
                review_time=excluded.review_time, provider=excluded.provider, model=excluded.model,
                status=excluded.status, decision=excluded.decision, confidence=excluded.confidence,
                rationale=excluded.rationale, validation_reason=excluded.validation_reason,
                telegram_status=excluded.telegram_status, telegram_error=excluded.telegram_error,
                payload_json=excluded.payload_json, updated_at=excluded.updated_at
        """, (
            review_key, trade_date, symbol, str(review.get("review_time") or now), candle_time,
            provider, str(review.get("model") or ""), str(review.get("status") or "UNKNOWN"),
            str(review.get("decision") or ""), review.get("confidence"),
            str(review.get("rationale") or "")[:2000],
            str(review.get("validation_reason") or "")[:1500],
            str(review.get("telegram_status") or ""), str(review.get("telegram_error") or "")[:1500],
            json.dumps(payload, ensure_ascii=False, default=str), now, now
        ))
    return review_key


def get_ai_reversal_reviews(trade_date=None, limit=500):
    import json
    query = "SELECT * FROM ai_reversal_reviews"
    params = []
    if trade_date:
        query += " WHERE trade_date=?"
        params.append(str(trade_date))
    query += " ORDER BY review_time DESC, symbol LIMIT ?"
    params.append(max(1, min(int(limit), 5000)))
    with connection() as conn:
        rows = conn.execute(query, params).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item.pop("payload_json") or "{}")
        except (TypeError, ValueError):
            item["payload"] = {}
        output.append(item)
    return output


def save_historical_15m_candles(symbol, rows, source="Angel One SmartAPI"):
    init_db()
    symbol = str(symbol).strip().upper()
    now = datetime.now(IST).isoformat(timespec="seconds")
    saved = 0
    with connection() as conn:
        for row in rows or []:
            stamp = row["timestamp"]
            if hasattr(stamp, "to_pydatetime"):
                stamp = stamp.to_pydatetime()
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=IST)
            else:
                stamp = stamp.astimezone(IST)
            cursor = conn.execute("""
                INSERT INTO historical_15m_candles
                (symbol, candle_time, open, high, low, close, volume, source, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, candle_time) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume,
                    source=excluded.source, saved_at=excluded.saved_at
            """, (
                symbol, stamp.isoformat(timespec="seconds"),
                float(row["open"]), float(row["high"]), float(row["low"]),
                float(row["close"]), int(row.get("volume", 0) or 0),
                str(source), now
            ))
            saved += 1
    return saved


def get_historical_15m_candles(symbol, trade_date=None, source=None):
    init_db()
    symbol = str(symbol).strip().upper()
    clauses = ["symbol=?"]
    params = [symbol]
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    query = (
        "SELECT candle_time AS timestamp, open, high, low, close, volume "
        "FROM historical_15m_candles WHERE " + " AND ".join(clauses) +
        " ORDER BY candle_time"
    )
    with connection() as conn:
        rows = conn.execute(query, tuple(params)).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        item["timestamp"] = datetime.fromisoformat(item["timestamp"]).astimezone(IST)
        output.append(item)
    return output


def get_historical_15m_symbols(trade_date=None, source=None):
    init_db()
    clauses = []
    params = []
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT symbol FROM historical_15m_candles" + where + " ORDER BY symbol",
            tuple(params),
        ).fetchall()
    return [row["symbol"] for row in rows]


def get_all_watchlist_symbols():
    init_db()
    with connection() as conn:
        rows = conn.execute("""
            SELECT DISTINCT symbol FROM daily_watchlist ORDER BY symbol
        """).fetchall()
    return [row["symbol"] for row in rows]



def get_historical_download_job():
    import json
    init_db()
    with connection() as conn:
        row = conn.execute("SELECT * FROM historical_download_jobs WHERE id=1").fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["symbols"] = json.loads(item.pop("symbols_json") or "[]")
        item["errors"] = json.loads(item.pop("errors_json") or "[]")
    except (TypeError, ValueError):
        item["symbols"] = []
        item["errors"] = []
    return item


def start_historical_download_job(symbols, start_date, end_date):
    import json
    init_db()
    now = datetime.now(IST).isoformat(timespec="seconds")
    clean = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    with connection() as conn:
        conn.execute("""
            INSERT INTO historical_download_jobs
            (id, symbols_json, next_symbol_index, start_date, end_date, total_saved,
             completed_chunks, failed_chunks, errors_json, status, updated_at)
            VALUES (1, ?, 0, ?, ?, 0, 0, 0, '[]', 'running', ?)
            ON CONFLICT(id) DO UPDATE SET
                symbols_json=excluded.symbols_json, next_symbol_index=0,
                start_date=excluded.start_date, end_date=excluded.end_date,
                total_saved=0, completed_chunks=0, failed_chunks=0,
                errors_json='[]', status='running', updated_at=excluded.updated_at
        """, (json.dumps(clean), str(start_date), str(end_date), now))


def update_historical_download_job(next_symbol_index, total_saved, completed_chunks,
                                   failed_chunks, errors, status="running"):
    import json
    init_db()
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            UPDATE historical_download_jobs
            SET next_symbol_index=?, total_saved=?, completed_chunks=?,
                failed_chunks=?, errors_json=?, status=?, updated_at=?
            WHERE id=1
        """, (int(next_symbol_index), int(total_saved), int(completed_chunks),
              int(failed_chunks), json.dumps(errors, ensure_ascii=False),
              str(status), now))


def get_local_model_enabled():
    value = get_app_setting("local_model_inference_enabled", "1")
    return str(value).strip().lower() not in {"0", "false", "no", "off", ""}


def set_local_model_enabled(enabled):
    set_app_setting("local_model_inference_enabled", "1" if enabled else "0")


def get_app_setting(key, default=None):
    init_db()
    with connection() as conn:
        row = conn.execute("SELECT setting_value FROM app_settings WHERE setting_key=?", (str(key),)).fetchone()
    return row["setting_value"] if row else default


def set_app_setting(key, value):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute(
            "INSERT INTO app_settings(setting_key,setting_value,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value, updated_at=excluded.updated_at",
            (str(key), str(value), now)
        )


def get_agent_setup_state(trade_date):
    import json
    init_db()
    with connection() as conn:
        rows = conn.execute(
            "SELECT symbol, state_json FROM agent_setup_state WHERE trade_date=?",
            (str(trade_date),)
        ).fetchall()
    state = {}
    for row in rows:
        try:
            state[row["symbol"]] = json.loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            continue
    return state


def save_agent_setup_state(symbol, trade_date, state):
    import json
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            INSERT INTO agent_setup_state(symbol, trade_date, state_json, updated_at)
            VALUES(?,?,?,?)
            ON CONFLICT(symbol) DO UPDATE SET
                trade_date=excluded.trade_date,
                state_json=excluded.state_json,
                updated_at=excluded.updated_at
        """, (str(symbol), str(trade_date), json.dumps(state, ensure_ascii=False), now))


def clear_expired_agent_setup_state(trade_date):
    with connection() as conn:
        conn.execute("DELETE FROM agent_setup_state WHERE trade_date<>?", (str(trade_date),))


def save_historical_5m_candles(symbol, rows, source="Yahoo Finance"):
    init_db()
    symbol = str(symbol).strip().upper()
    now = datetime.now(IST).isoformat(timespec="seconds")
    saved = 0
    with connection() as conn:
        for row in rows or []:
            stamp = row["timestamp"]
            if hasattr(stamp, "to_pydatetime"):
                stamp = stamp.to_pydatetime()
            stamp = stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp.astimezone(IST)
            conn.execute("""
                INSERT INTO historical_5m_candles
                (symbol, candle_time, open, high, low, close, volume, source, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, candle_time, source) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume, saved_at=excluded.saved_at
            """, (symbol, stamp.isoformat(timespec="seconds"), float(row["open"]),
                  float(row["high"]), float(row["low"]), float(row["close"]),
                  int(row.get("volume", 0) or 0), str(source), now))
            saved += 1
    return saved


def get_historical_5m_candles(symbol, trade_date=None, source=None):
    init_db()
    clauses = ["symbol=?"]
    params = [str(symbol).strip().upper()]
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    with connection() as conn:
        rows = conn.execute(
            "SELECT candle_time AS timestamp, open, high, low, close, volume FROM historical_5m_candles WHERE "
            + " AND ".join(clauses) + " ORDER BY candle_time", tuple(params)
        ).fetchall()
    return [{**dict(row), "timestamp": datetime.fromisoformat(row["timestamp"]).astimezone(IST)} for row in rows]


def get_historical_5m_symbols(trade_date=None, source=None):
    init_db()
    clauses, params = [], []
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connection() as conn:
        rows = conn.execute("SELECT DISTINCT symbol FROM historical_5m_candles" + where + " ORDER BY symbol", tuple(params)).fetchall()
    return [row["symbol"] for row in rows]

def save_historical_1h_candles(symbol, rows, source="Yahoo Finance"):
    init_db()
    symbol = str(symbol).strip().upper()
    now = datetime.now(IST).isoformat(timespec="seconds")
    saved = 0
    with connection() as conn:
        for row in rows or []:
            stamp = row["timestamp"]
            if hasattr(stamp, "to_pydatetime"):
                stamp = stamp.to_pydatetime()
            stamp = stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp.astimezone(IST)
            conn.execute("""
                INSERT INTO historical_1h_candles
                (symbol, candle_time, open, high, low, close, volume, source, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, candle_time, source) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume, saved_at=excluded.saved_at
            """, (symbol, stamp.isoformat(timespec="seconds"), float(row["open"]),
                  float(row["high"]), float(row["low"]), float(row["close"]),
                  int(row.get("volume", 0) or 0), str(source), now))
            saved += 1
    return saved


def get_historical_1h_candles(symbol, trade_date=None, source=None):
    init_db()
    clauses = ["symbol=?"]
    params = [str(symbol).strip().upper()]
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    with connection() as conn:
        rows = conn.execute(
            "SELECT candle_time AS timestamp, open, high, low, close, volume FROM historical_1h_candles WHERE "
            + " AND ".join(clauses) + " ORDER BY candle_time", tuple(params)
        ).fetchall()
    return [{**dict(row), "timestamp": datetime.fromisoformat(row["timestamp"]).astimezone(IST)} for row in rows]


def get_historical_1h_symbols(trade_date=None, source=None):
    init_db()
    clauses, params = [], []
    if trade_date is not None:
        day = trade_date.isoformat() if hasattr(trade_date, "isoformat") else str(trade_date)
        clauses.append("substr(candle_time,1,10)=?")
        params.append(day)
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connection() as conn:
        rows = conn.execute("SELECT DISTINCT symbol FROM historical_1h_candles" + where + " ORDER BY symbol", tuple(params)).fetchall()
    return [row["symbol"] for row in rows]

def get_historical_1h_context_symbols(min_candles=24, source=None, through_date=None):
    init_db()
    clauses = []
    params = []
    if source is not None:
        clauses.append("source=?")
        params.append(str(source))
    if through_date is not None:
        day = through_date.isoformat() if hasattr(through_date, "isoformat") else str(through_date)
        clauses.append("substr(candle_time,1,10)<=?")
        params.append(day)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(int(min_candles))
    with connection() as conn:
        rows = conn.execute(
            "SELECT symbol FROM historical_1h_candles" + where
            + " GROUP BY symbol HAVING COUNT(*) >= ? ORDER BY symbol",
            tuple(params),
        ).fetchall()
    return [row["symbol"] for row in rows]



def save_pattern_reference_state(symbol, timeframe, trade_date, candle):
    now = datetime.now(IST).isoformat(timespec="seconds")
    stamp = candle.name
    if hasattr(stamp, "to_pydatetime"):
        stamp = stamp.to_pydatetime()
    if hasattr(stamp, "isoformat"):
        stamp = stamp.isoformat()
    with connection() as conn:
        conn.execute("""
            INSERT INTO pattern_reference_state
            (symbol,timeframe,trade_date,candle_time,candle_open,candle_high,candle_low,candle_close,candle_volume,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(symbol,timeframe,trade_date) DO UPDATE SET
                candle_time=excluded.candle_time,candle_open=excluded.candle_open,
                candle_high=excluded.candle_high,candle_low=excluded.candle_low,
                candle_close=excluded.candle_close,candle_volume=excluded.candle_volume,
                updated_at=excluded.updated_at
        """, (str(symbol).upper(),str(timeframe),str(trade_date),
              str(stamp),float(candle["Open"]),float(candle["High"]),float(candle["Low"]),
              float(candle["Close"]),int(candle["Volume"] or 0),now))


def claim_gapup_5m_pattern_alert(alert):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT status, updated_at FROM gapup_5m_pattern_alerts WHERE trade_date=? AND symbol=?",
            (str(alert["trade_date"]), str(alert["symbol"]).upper()),
        ).fetchone()
        if existing and existing["status"] == "sent":
            return False
        if existing and existing["status"] == "sending":
            try:
                updated = datetime.fromisoformat(existing["updated_at"])
                if (datetime.now(IST) - updated).total_seconds() < 600:
                    return False
            except ValueError:
                pass
        conn.execute("""
            INSERT INTO gapup_5m_pattern_alerts (
                trade_date,symbol,company,signal_time,pattern_type,previous_close,gap_open,
                candle1_json,candle2_json,candle3_json,status,error,created_at,updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,'sending','',?,?)
            ON CONFLICT(trade_date,symbol) DO UPDATE SET
                company=excluded.company,signal_time=excluded.signal_time,
                pattern_type=excluded.pattern_type,previous_close=excluded.previous_close,
                gap_open=excluded.gap_open,candle1_json=excluded.candle1_json,
                candle2_json=excluded.candle2_json,candle3_json=excluded.candle3_json,
                status='sending',error='',updated_at=excluded.updated_at
        """, (
            str(alert["trade_date"]), str(alert["symbol"]).upper(), str(alert.get("company", "")),
            str(alert["signal_time"]), str(alert["pattern_type"]), float(alert["previous_close"]),
            float(alert["gap_open"]), str(alert["candle1_json"]), str(alert["candle2_json"]),
            str(alert["candle3_json"]), now, now,
        ))
        return True


def finish_gapup_5m_pattern_alert(trade_date, symbol, status, error=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            UPDATE gapup_5m_pattern_alerts
            SET status=?,error=?,updated_at=?
            WHERE trade_date=? AND symbol=?
        """, (str(status), str(error)[:1000], now, str(trade_date), str(symbol).upper()))


def get_gapup_5m_pattern_alerts(trade_date=None):
    init_db()
    day = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM gapup_5m_pattern_alerts WHERE trade_date=? ORDER BY signal_time,symbol",
            (str(day),),
        ).fetchall()
    return [dict(row) for row in rows]


def claim_pattern_scheduler_run(run_key, timeframe, trade_date, candle_close, max_attempts=3, retry_after_seconds=60, stale_after_minutes=20):
    from datetime import datetime
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT status, attempts, updated_at FROM pattern_scheduler_runs WHERE run_key=?",
            (str(run_key),)
        ).fetchone()
        attempts = int(existing["attempts"]) if existing else 0
        if existing:
            if existing["status"] in {"success", "partial"}:
                return False
            try:
                age = (now_dt - datetime.fromisoformat(existing["updated_at"])).total_seconds()
            except (TypeError, ValueError):
                age = retry_after_seconds
            if existing["status"] == "running" and age < stale_after_minutes * 60:
                return False
            if existing["status"] == "failed" and age < retry_after_seconds:
                return False
            if attempts >= max_attempts:
                return False
        attempts += 1
        conn.execute("""
            INSERT INTO pattern_scheduler_runs
            (run_key,timeframe,trade_date,candle_close,status,attempts,started_at,finished_at,updated_at)
            VALUES(?,?,?,?, 'running', ?, ?, NULL, ?)
            ON CONFLICT(run_key) DO UPDATE SET
                status='running', attempts=excluded.attempts,
                started_at=excluded.started_at, finished_at=NULL, updated_at=excluded.updated_at,
                message='', errors_json='[]'
        """, (str(run_key), str(timeframe), str(trade_date), str(candle_close), attempts, now, now))
        return True


def finish_pattern_scheduler_run(run_key, status, scanned_count=0, matches=None, alerts_sent=0, message="", errors=None):
    import json
    now = datetime.now(IST).isoformat(timespec="seconds")
    matches = list(matches or [])
    errors = [str(error)[:500] for error in (errors or [])[:50]]
    with connection() as conn:
        conn.execute("""
            UPDATE pattern_scheduler_runs
            SET status=?, finished_at=?, updated_at=?, scanned_count=?, matches_count=?,
                alerts_sent=?, message=?, matches_json=?, errors_json=?
            WHERE run_key=?
        """, (
            str(status), now, now, int(scanned_count), len(matches), int(alerts_sent),
            str(message)[:1000],
            json.dumps(matches, ensure_ascii=False, default=str, separators=(",", ":")),
            json.dumps(errors, ensure_ascii=False),
            str(run_key),
        ))


def claim_pattern_scheduler_alert(alert_key, timeframe, trade_date, symbol, signal_time, retry_after_seconds=30, stale_after_minutes=10):
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT status, updated_at FROM pattern_scheduler_alerts WHERE alert_key=?",
            (str(alert_key),)
        ).fetchone()
        # Once a BUY alert is reserved, never auto-retry an in-progress
        # send after a restart. Telegram may already have accepted the message
        # before the app lost its connection or process.
        if existing and existing["status"] in {"sent", "sending", "uncertain"}:
            return False
        if existing and existing["status"] == "failed":
            try:
                age = (now_dt - datetime.fromisoformat(existing["updated_at"])).total_seconds()
            except (TypeError, ValueError):
                age = retry_after_seconds
            if age < retry_after_seconds:
                return False
        conn.execute("""
            INSERT INTO pattern_scheduler_alerts
            (alert_key,timeframe,trade_date,symbol,signal_time,status,error,created_at,updated_at)
            VALUES(?,?,?,?,?,'sending','',?,?)
            ON CONFLICT(alert_key) DO UPDATE SET
                status='sending', error='', updated_at=excluded.updated_at
        """, (str(alert_key), str(timeframe), str(trade_date), str(symbol), str(signal_time), now, now))
        return True


def finish_pattern_scheduler_alert(alert_key, status, error=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            UPDATE pattern_scheduler_alerts
            SET status=?, error=?, updated_at=?
            WHERE alert_key=?
        """, (str(status), str(error)[:1000], now, str(alert_key)))


def claim_pattern_breakout_daily_alert(
    trade_date,
    symbol,
    timeframe,
    signal_time,
    alert_key,
    retry_after_seconds=30,
):
    """Reserve one breakout BUY alert per stock per trading day, across timeframes."""
    init_db()
    now_dt = datetime.now(IST)
    now = now_dt.isoformat(timespec="seconds")
    trade_date = str(trade_date)
    symbol = str(symbol).strip().upper()
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            """
            SELECT status, updated_at FROM pattern_breakout_daily_alerts
            WHERE trade_date=? AND symbol=?
            """,
            (trade_date, symbol),
        ).fetchone()

        # A sent or in-progress alert permanently locks this stock for today.
        # Do not expire "sending": Telegram may have accepted the message just
        # before the Streamlit process restarted or lost its connection.
        if existing and existing["status"] in {"sent", "sending", "uncertain"}:
            return False

        if existing and existing["status"] == "failed":
            try:
                age = (now_dt - datetime.fromisoformat(existing["updated_at"])).total_seconds()
            except (TypeError, ValueError):
                age = retry_after_seconds
            if age < retry_after_seconds:
                return False

        conn.execute(
            """
            INSERT INTO pattern_breakout_daily_alerts
            (trade_date,symbol,timeframe,signal_time,alert_key,status,error,created_at,updated_at)
            VALUES(?,?,?,?,?,'sending','',?,?)
            ON CONFLICT(trade_date,symbol) DO UPDATE SET
                timeframe=excluded.timeframe,
                signal_time=excluded.signal_time,
                alert_key=excluded.alert_key,
                status='sending',
                error='',
                updated_at=excluded.updated_at
            """,
            (trade_date, symbol, str(timeframe), str(signal_time), str(alert_key), now, now),
        )
        return True


def finish_pattern_breakout_daily_alert(trade_date, symbol, status, error=""):
    init_db()
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute(
            """
            UPDATE pattern_breakout_daily_alerts
            SET status=?, error=?, updated_at=?
            WHERE trade_date=? AND symbol=?
            """,
            (str(status), str(error)[:1000], now, str(trade_date), str(symbol).strip().upper()),
        )


def get_pattern_breakout_daily_alerted_symbols(trade_date):
    """Return stocks already alerted or reserved for an alert on this trading day."""
    init_db()
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT symbol FROM pattern_breakout_daily_alerts
            WHERE trade_date=? AND status IN ('sending','sent','uncertain')
            """,
            (str(trade_date),),
        ).fetchall()
    return {str(row["symbol"]).strip().upper() for row in rows}


def get_pattern_scheduler_runs(limit=20):
    import json
    init_db()
    with connection() as conn:
        rows = conn.execute(
            "SELECT * FROM pattern_scheduler_runs ORDER BY started_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),)
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        for source, target in (("matches_json", "matches"), ("errors_json", "errors")):
            try:
                item[target] = json.loads(item.pop(source) or "[]")
            except (TypeError, ValueError):
                item[target] = []
        result.append(item)
    return result
