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
