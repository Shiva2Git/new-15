import json
import logging
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import claim_gapup_5m_pattern_alert, finish_gapup_5m_pattern_alert
from scanner import load_nifty500

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
BATCH_SIZE = 20
MAX_INTRADAY_LOOKBACK_DAYS = 60
PATTERN_START = time(9, 15)
PATTERN_END = time(9, 25)
SCAN_START = time(9, 25)
SCAN_END = time(9, 30)


def _ticker_frame(data, ticker):
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        for level in range(data.columns.nlevels):
            if ticker in data.columns.get_level_values(level):
                data = data.xs(ticker, axis=1, level=level)
                break
        else:
            return None
    required = {"Open", "High", "Low", "Close"}
    if not required.issubset(data.columns):
        return None
    frame = data.copy()
    index = pd.to_datetime(frame.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    frame.index = index
    for column in (*required, "Volume"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["Open", "High", "Low", "Close"]).sort_index()


def _ohlc(row):
    return {
        "open": float(row["Open"]),
        "high": float(row["High"]),
        "low": float(row["Low"]),
        "close": float(row["Close"]),
        "volume": int(float(row.get("Volume", 0))) if pd.notna(row.get("Volume", 0)) else 0,
    }


def detect_gapup_two_candle_pattern(candles, previous_close):
    """Opening gap-up followed by two bullish 5m candles with no meaningful lower wick."""
    if len(candles) != 2 or float(previous_close) <= 0:
        return None
    c1, c2 = candles
    try:
        if c1["open"] <= float(previous_close):
            return None
        for candle in (c1, c2):
            if candle["close"] <= candle["open"]:
                return None
            lower_wick = candle["open"] - candle["low"]
            tolerance = max(0.01, abs(candle["open"]) * 0.00005)
            if lower_wick < -tolerance or lower_wick > tolerance:
                return None
        if c2["close"] <= c1["close"]:
            return None
        return {
            "pattern_type": "TWO_BULLISH_NO_LOWER_WICK",
            "gap_pct": round((c1["open"] / float(previous_close) - 1) * 100, 3),
            "first_lower_wick": round(max(0.0, c1["open"] - c1["low"]), 4),
            "second_lower_wick": round(max(0.0, c2["open"] - c2["low"]), 4),
        }
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


# Backwards-compatible name for any existing imports.
detect_gapup_three_candle_pattern = detect_gapup_two_candle_pattern


def _previous_close(daily_data, ticker, trade_date):
    frame = _ticker_frame(daily_data, ticker)
    if frame is None or frame.empty:
        return None
    previous = frame[frame.index.date < trade_date]
    if previous.empty:
        return None
    return float(previous.iloc[-1]["Close"])


def _first_two_completed_5m(intraday_data, ticker, trade_date, now):
    frame = _ticker_frame(intraday_data, ticker)
    if frame is None or frame.empty:
        return None
    start = datetime.combine(trade_date, time(9, 15), tzinfo=IST)
    expected = [start, start + timedelta(minutes=5)]
    if now < start + timedelta(minutes=10):
        return None
    rows = []
    for stamp in expected:
        if stamp not in frame.index or stamp + timedelta(minutes=5) > now:
            return None
        rows.append(_ohlc(frame.loc[stamp]))
    return rows


def fetch_gapup_5m_chart(symbol, trade_date):
    if isinstance(trade_date, str):
        trade_date = date.fromisoformat(trade_date)
    start = trade_date.isoformat()
    end = (trade_date + timedelta(days=1)).isoformat()
    data = yf.download(
        f"{str(symbol).upper()}.NS",
        start=start,
        end=end,
        interval="5m",
        auto_adjust=False,
        prepost=False,
        progress=False,
        threads=False,
        timeout=25,
    )
    frame = _ticker_frame(data, f"{str(symbol).upper()}.NS")
    if frame is None or frame.empty:
        return pd.DataFrame(), "Yahoo Finance"
    rows = []
    for stamp, row in frame.iterrows():
        rows.append({"timestamp": stamp, **_ohlc(row)})
    return pd.DataFrame(rows), "Yahoo Finance 5m"


def scan_gapup_5m_patterns(trade_date=None, now=None, progress_callback=None, send_alerts=True, historical=False):
    now = now or datetime.now(IST)
    now = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date")
    if trade_date.weekday() >= 5:
        raise RuntimeError("NSE is closed on weekends.")
    oldest_allowed = now.date() - timedelta(days=MAX_INTRADAY_LOOKBACK_DAYS - 1)
    if trade_date < oldest_allowed:
        raise RuntimeError(
            f"Yahoo Finance 5-minute history is limited to about {MAX_INTRADAY_LOOKBACK_DAYS} days. "
            f"Choose {oldest_allowed.isoformat()} or a later date."
        )
    if historical:
        now = datetime.combine(trade_date, time(15, 31), tzinfo=IST)
    else:
        if trade_date != now.date():
            raise RuntimeError("The live scanner only scans today's market session.")
        if now.time() < SCAN_START or now.time() > SCAN_END:
            raise RuntimeError("The live two-candle opening pattern scan runs from 9:25 AM until 9:30 AM IST only.")
    universe = load_nifty500()
    matches, errors, scanned = [], [], 0
    total_batches = (len(universe) + BATCH_SIZE - 1) // BATCH_SIZE
    if progress_callback:
        progress_callback("download", 0, total_batches)
    for offset in range(0, len(universe), BATCH_SIZE):
        if not historical and datetime.now(IST).time() > SCAN_END:
            errors.append("Live scan stopped at the 9:30 AM IST cutoff.")
            break
        batch = universe[offset:offset + BATCH_SIZE]
        tickers = [item["ticker"] for item in batch]
        try:
            intraday = yf.download(
                tickers=tickers, start=trade_date.isoformat(),
                end=(trade_date + timedelta(days=1)).isoformat(),
                interval="5m", group_by="ticker", auto_adjust=False,
                prepost=False, progress=False, threads=min(4, len(tickers)), timeout=30,
            )
            daily = yf.download(
                tickers=tickers, start=(trade_date - timedelta(days=10)).isoformat(),
                end=(trade_date + timedelta(days=1)).isoformat(),
                interval="1d", group_by="ticker", auto_adjust=False,
                prepost=False, progress=False, threads=min(4, len(tickers)), timeout=30,
            )
        except Exception as exc:
            logger.exception("Gap-up 5m scan download failed for batch %s", offset)
            errors.append(str(exc))
            scanned += len(batch)
            if progress_callback:
                completed_batches = min(offset // BATCH_SIZE + 1, total_batches)
                progress_callback("download", completed_batches, total_batches)
                progress_callback("scan", scanned, len(universe))
            continue

        if progress_callback:
            completed_batches = min(offset // BATCH_SIZE + 1, total_batches)
            progress_callback("download", completed_batches, total_batches)
            progress_callback("scan", scanned, len(universe))

        for item in batch:
            ticker = item["ticker"]
            scanned += 1
            try:
                previous_close = _previous_close(daily, ticker, trade_date)
                candles = _first_two_completed_5m(intraday, ticker, trade_date, now)
                if previous_close is None or candles is None:
                    continue
                detected = detect_gapup_two_candle_pattern(candles, previous_close)
                if not detected:
                    continue
                matches.append({
                    "trade_date": trade_date.isoformat(),
                    "symbol": item["symbol"],
                    "company": item.get("company", ""),
                    "signal_time": datetime.combine(trade_date, time(9, 25), tzinfo=IST).isoformat(),
                    "previous_close": previous_close,
                    "gap_open": candles[0]["open"],
                    "candles": candles,
                    **detected,
                })
            except Exception as exc:
                logger.exception("Could not evaluate gap-up pattern for %s", item["symbol"])
                errors.append(f"{item['symbol']}: {exc}")
            if progress_callback and (scanned % 10 == 0 or scanned == len(universe)):
                progress_callback("scan", scanned, len(universe))

    sent, failed = 0, 0
    if send_alerts and not historical:
        from telegram_alerts import send_gapup_5m_pattern_alert
    for match in matches:
        if not send_alerts or historical:
            continue
        if datetime.now(IST).time() > SCAN_END:
            errors.append("Telegram alert sending stopped at the 9:30 AM IST cutoff.")
            break
        stored = {
            **match,
            "candle1_json": json.dumps(match["candles"][0], separators=(",", ":")),
            "candle2_json": json.dumps(match["candles"][1], separators=(",", ":")),
            "candle3_json": "{}",
        }
        if not claim_gapup_5m_pattern_alert(stored):
            continue
        try:
            send_gapup_5m_pattern_alert(match)
            finish_gapup_5m_pattern_alert(match["trade_date"], match["symbol"], "sent")
            sent += 1
        except Exception as exc:
            finish_gapup_5m_pattern_alert(match["trade_date"], match["symbol"], "failed", str(exc))
            errors.append(f"{match['symbol']} Telegram: {exc}")
            failed += 1
    return {
        "trade_date": trade_date.isoformat(),
        "universe_count": len(universe),
        "scanned": scanned,
        "matches": matches,
        "alerts_sent": sent,
        "alerts_failed": failed,
        "errors": errors,
    }
