import logging
from datetime import date, datetime, timedelta, time
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import get_app_setting, set_app_setting
from scanner import load_nifty500
# Telegram alert function is imported lazily after a valid three-candle setup is found.

IST = ZoneInfo("Asia/Kolkata")
TIMEFRAMES = {"5m": ("5m", 5), "15m": ("15m", 15), "1h": ("60m", 60)}
MIN_PRICE, MAX_PRICE, MIN_VOLUME, BATCH_SIZE = 100.0, 3000.0, 10000, 40
logger = logging.getLogger(__name__)


def get_active_pattern_timeframes(moment=None):
    """The three-candle setup is evaluated only on completed 15-minute candles."""
    moment = moment or datetime.now(IST)
    current = moment.astimezone(IST).time() if moment.tzinfo else moment.time()
    if time(9, 31) <= current <= time(15, 31):
        return {"15m": TIMEFRAMES["15m"]}
    return {}


def _extract_symbol_frame(data, ticker):
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        for level in range(data.columns.nlevels):
            if ticker in data.columns.get_level_values(level):
                data = data.xs(ticker, axis=1, level=level)
                break
        else:
            return None
    columns = ["Open", "High", "Low", "Close", "Volume"]
    if any(col not in data.columns for col in columns):
        return None
    frame = data[columns].dropna().copy()
    if frame.empty:
        return None
    index = pd.to_datetime(frame.index)
    frame.index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    return frame.sort_index()


def detect_three_candle_pattern(frame):
    """Match the shared image: large bullish candle, small bullish candle, then doji."""
    if frame is None or len(frame) < 3:
        return None
    rows = frame.iloc[-3:]
    first, second, third = (rows.iloc[i] for i in range(3))
    values = []
    for candle in (first, second, third):
        op, high, low, close = (float(candle[k]) for k in ("Open", "High", "Low", "Close"))
        if low <= 0 or high < low:
            return None
        values.append({"open": op, "high": high, "low": low, "close": close,
                       "body": abs(close - op), "range": max(high - low, 0.000001)})
    a, b, c = values
    first_body = a["body"]
    if first_body <= 0 or a["close"] <= a["open"]:
        return None
    # Candle 1 must be the clear bullish impulse candle.
    if first_body < a["range"] * 0.50:
        return None
    # Candle 2 is a compact bullish candle holding in the upper half of candle 1.
    if b["close"] <= b["open"] or b["body"] > first_body * 0.35:
        return None
    if b["range"] > first_body * 0.60:
        return None
    midpoint = a["open"] + first_body * 0.50
    upper_zone = a["open"] + first_body * 0.60
    if b["low"] < midpoint or (b["open"] + b["close"]) / 2 < upper_zone:
        return None
    # Candle 3 is a small-bodied doji/cross in the same upper consolidation zone.
    if c["body"] > c["range"] * 0.25 or c["range"] > first_body * 0.60:
        return None
    if c["low"] < midpoint or (c["open"] + c["close"]) / 2 < upper_zone:
        return None

    stamp = rows.index[-1]
    if hasattr(stamp, "to_pydatetime"):
        stamp = stamp.to_pydatetime()
    return {
        "pattern": "Three-candle bullish impulse + pause + doji",
        "signal_time": stamp,
        "entry_reference": c["close"],
        "breakout_level": a["close"],
        "stop_reference": min(a["low"], b["low"], c["low"]),
        "reference_candle_1_time": rows.index[0],
        "reference_candle_2_time": rows.index[1],
        "setup_time": stamp,
        "open": c["open"], "high": c["high"], "low": c["low"],
        "close": c["close"], "volume": int(float(third["Volume"] or 0)),
        "first_candle": {"open": a["open"], "high": a["high"], "low": a["low"], "close": a["close"]},
        "second_candle": {"open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"]},
        "third_candle": {"open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"]},
    }


def detect_bullish_continuations(frame):
    """Return all confirmed bullish impulse / 1-3 bar pullback breakouts in a session."""
    if frame is None or len(frame) < 3:
        return []
    rows = frame.iloc[-1 * len(frame):].reset_index()
    signals = []
    # Each candidate's final row is the completed bullish breakout candle.
    for signal_index in range(2, len(rows)):
        signal = rows.iloc[signal_index]
        op, high, low, close, volume = (
            float(signal[k]) for k in ("Open", "High", "Low", "Close", "Volume")
        )
        if close <= op or volume <= MIN_VOLUME:
            continue
        found = None
        for count in (1, 2, 3):
            impulse_index = signal_index - count - 1
            if impulse_index < 0:
                continue
            impulse = rows.iloc[impulse_index]
            pullback = rows.iloc[impulse_index + 1:signal_index]
            body = float(impulse["Close"]) - float(impulse["Open"])
            candle_range = max(float(impulse["High"]) - float(impulse["Low"]), 0.01)
            if body <= 0 or body < candle_range * 0.45:
                continue
            if any(float(c["High"]) - float(c["Low"]) > body * 0.75 for _, c in pullback.iterrows()):
                continue
            breakout = float(pullback["High"].max())
            if close <= breakout:
                continue
            stamp = signal["Datetime"]
            if hasattr(stamp, "to_pydatetime"):
                stamp = stamp.to_pydatetime()
            found = {
                "pattern": f"Bullish impulse + {count}-candle pullback breakout",
                "breakout_level": breakout, "entry_reference": close,
                "volume": int(volume), "signal_time": stamp,
                "impulse_time": impulse["Datetime"],
                "stop_reference": float(pullback["Low"].min()),
                "open": op, "high": high, "low": low, "close": close,
            }
            break
        if found:
            signals.append(found)
    return signals


def detect_bullish_continuation(frame):
    """Compatibility helper: return the latest confirmed setup only."""
    signals = detect_bullish_continuations(frame)
    return signals[-1] if signals else None


def _download_batch(tickers, interval, start, end):
    try:
        return yf.download(tickers=tickers, start=start, end=end, interval=interval,
                           group_by="ticker", auto_adjust=False, prepost=False,
                           progress=False, threads=True, timeout=25)
    except Exception:
        logger.exception("Yahoo Finance download failed: %s", interval)
        return None


def scan_bullish_patterns(trade_date=None, progress_callback=None, send_alerts=False, timeframes=None):
    """Gain-prefilter Nifty500 EQ stocks, then match the latest three completed 15m candles."""
    from global_settings import get_global_settings

    now = datetime.now(IST)
    selected_day = now.date() if trade_date is None else (
        trade_date.date() if isinstance(trade_date, datetime) else
        trade_date if isinstance(trade_date, date) else date.fromisoformat(str(trade_date))
    )
    if selected_day.weekday() >= 5:
        raise ValueError("Selected date is a weekend; choose an NSE trading day.")
    if selected_day > now.date():
        raise ValueError("Future dates cannot be scanned.")

    settings = get_global_settings()
    minimum = float(settings["min_gain_pct"])
    maximum = float(settings["max_gain_pct"])
    universe = load_nifty500()
    if not universe:
        raise RuntimeError("Nifty 500 EQ universe is unavailable.")
    metadata = {row["ticker"]: row for row in universe}
    tickers = list(metadata)
    start, end = selected_day.isoformat(), (selected_day + timedelta(days=1)).isoformat()
    is_today = selected_day == now.date()
    gain_scan_after = datetime.combine(selected_day, time(9, 31), tzinfo=IST)
    if is_today and now < gain_scan_after:
        return {
            "scanned": 0, "gain_checked": 0, "shortlisted": 0, "alerts": 0,
            "results": [], "shortlisted_stocks": [], "timeframes": ["15m"],
            "status": "waiting_for_first_completed_15m_candle",
        }

    def only_completed(frame):
        if frame is None or frame.empty:
            return None
        frame = frame[frame.index.date == selected_day]
        if is_today:
            frame = frame[frame.index + pd.Timedelta(minutes=15) <= now]
        return frame

    total = len(tickers)
    done = gain_checked = alerts = 0
    matches, shortlisted = [], []

    for offset in range(0, len(tickers), BATCH_SIZE):
        batch = tickers[offset:offset + BATCH_SIZE]
        # One 15m download serves both the gain filter and the three-candle pattern check.
        data = _download_batch(batch, "15m", start, end)
        for ticker in batch:
            frame = only_completed(_extract_symbol_frame(data, ticker))
            gain_checked += 1
            done += 1
            if progress_callback:
                progress_callback(done, total)
            if frame is None or len(frame) < 3:
                continue

            session_start = datetime.combine(selected_day, time(9, 15), tzinfo=IST)
            frame = frame[frame.index >= session_start]
            if len(frame) < 3:
                continue

            # Existing first-level filter remains based on the latest completed 15m OPEN -> CLOSE gain.
            gain_candle = frame.iloc[-1]
            candle_start = frame.index[-1]
            candle_end = candle_start + timedelta(minutes=15)
            candle_open, candle_close = float(gain_candle["Open"]), float(gain_candle["Close"])
            if candle_open <= 0:
                continue
            gain_pct = ((candle_close - candle_open) / candle_open) * 100.0
            if not minimum <= gain_pct <= maximum:
                continue

            info = metadata[ticker]
            shortlisted.append({
                "symbol": info["symbol"], "company": info.get("company", ""),
                "candle_time": candle_start.isoformat(timespec="minutes"),
                "candle_end": candle_end.isoformat(timespec="minutes"),
                "open": round(candle_open, 2), "close": round(candle_close, 2),
                "gain_pct": round(gain_pct, 4),
            })

            # Alert only after the third candle has fully closed; no 5m or 1h data is requested.
            setup = detect_three_candle_pattern(frame)
            if not setup:
                continue
            signal_end = setup["signal_time"] + timedelta(minutes=15)
            if signal_end > now and is_today:
                continue
            row = {
                "symbol": info["symbol"], "company": info.get("company", ""),
                "timeframe": "15m", "price": float(setup["close"]),
                "gain_pct": gain_pct, **setup,
            }
            matches.append(row)
            if send_alerts:
                stamp = setup["signal_time"].isoformat()
                key = f"three_candle_15m_sent:{selected_day}:{row['symbol']}:{stamp}"
                if get_app_setting(key, "0") != "1":
                    try:
                        from telegram_alerts import send_three_candle_15m_alert
                        send_three_candle_15m_alert(row)
                        set_app_setting(key, "1")
                        alerts += 1
                    except Exception:
                        logger.exception("Telegram three-candle alert failed: %s", row["symbol"])

    matches.sort(key=lambda x: (x["symbol"], str(x["signal_time"])))
    if progress_callback:
        progress_callback(total, total)
    return {
        "scanned": gain_checked, "pattern_stock_checks": len(shortlisted),
        "gain_checked": gain_checked, "shortlisted": len(shortlisted),
        "shortlisted_stocks": shortlisted, "alerts": alerts,
        "results": matches, "timeframes": ["15m"], "status": "success",
    }
