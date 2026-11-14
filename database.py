import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

DB_PATH = Path("data/market_watch.db")

@contextmanager
def connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with connection() as conn:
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
        for row in rows:
            conn.execute("""
                INSERT INTO daily_watchlist
                (trade_date, symbol, company, candle_time, open, high, low, close,
                 volume, gain_pct, fetched_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, symbol) DO NOTHING
            """, (
                trade_date, row["symbol"], row.get("company", ""), row["candle_time"],
                row["open"], row["high"], row["low"], row["close"],
                int(row.get("volume", 0)), row["gain_pct"], now, source
            ))
        conn.execute("""
            INSERT INTO scan_runs
            (trade_date, started_at, finished_at, source, scanned_count,
             selected_count, status, message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (trade_date, now, now, source, int(scanned_count), len(rows), status, message))

def get_watchlist(trade_date=None):
    trade_date = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        return conn.execute("""
            SELECT * FROM daily_watchlist
            WHERE trade_date = ?
            ORDER BY gain_pct DESC
        """, (trade_date,)).fetchall()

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
                volume, status, error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sending', '', ?, ?)
            ON CONFLICT(trade_date, symbol, candle_time, fib_ratio) DO UPDATE SET
                company=excluded.company,
                fib_price=excluded.fib_price,
                signal_price=excluded.signal_price,
                candle_open=excluded.candle_open,
                candle_high=excluded.candle_high,
                candle_low=excluded.candle_low,
                candle_close=excluded.candle_close,
                volume=excluded.volume,
                status='sending',
                error='',
                updated_at=excluded.updated_at
        """, (
            trade_date, alert["symbol"], alert.get("company", ""), alert["candle_time"],
            float(alert["fib_ratio"]), float(alert["fib_price"]), float(alert["signal_price"]),
            float(alert["candle_open"]), float(alert["candle_high"]), float(alert["candle_low"]),
            float(alert["candle_close"]), int(alert.get("volume", 0)), now, now
        ))
        return True

def finish_fib_alert(trade_date, symbol, candle_time, fib_ratio, status, error=""):
    now = datetime.now(IST).isoformat(timespec="seconds")
    with connection() as conn:
        conn.execute("""
            UPDATE fib_alerts
            SET status = ?, error = ?, updated_at = ?
            WHERE trade_date = ? AND symbol = ? AND candle_time = ? AND fib_ratio = ?
        """, (status, str(error)[:1000], now, str(trade_date), symbol, str(candle_time), float(fib_ratio)))

def get_fib_alerts(trade_date=None, limit=100):
    trade_date = trade_date or datetime.now(IST).date().isoformat()
    with connection() as conn:
        return conn.execute("""
            SELECT * FROM fib_alerts
            WHERE trade_date = ?
            ORDER BY candle_time DESC, fib_ratio DESC
            LIMIT ?
        """, (str(trade_date), int(limit))).fetchall()
