import logging
from datetime import date, datetime, timedelta, time
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import get_app_setting, set_app_setting
from scanner import load_nifty500
from telegram_alerts import send_pattern_breakout_alert

IST = ZoneInfo("Asia/Kolkata")
TIMEFRAMES = {"5m": ("5m", 5), "15m": ("15m", 15), "1h": ("60m", 60)}
MIN_PRICE, MAX_PRICE, MIN_VOLUME, BATCH_SIZE = 150.0, 3000.0, 10000, 40
logger = logging.getLogger(__name__)


def get_active_pattern_timeframes(moment=None):
    moment = moment or datetime.now(IST)
    current = moment.astimezone(IST).time() if moment.tzinfo else moment.time()
    if time(9, 15) <= current <= time(10, 0):
        return {"5m": TIMEFRAMES["5m"]}
    if time(10, 1) <= current <= time(15, 31):
        return {"15m": TIMEFRAMES["15m"], "1h": TIMEFRAMES["1h"]}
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
    """Scan the selected session's active timeframes; after close scan the full day's 3 TFs."""
    now = datetime.now(IST)
    selected_day = now.date() if trade_date is None else (
        trade_date if isinstance(trade_date, date) else date.fromisoformat(str(trade_date))
    )
    if selected_day.weekday() >= 5:
        raise ValueError("Selected date is a weekend; choose an NSE trading day.")
    if selected_day > now.date():
        raise ValueError("Future dates cannot be scanned.")

    if timeframes is not None:
        active = {key: TIMEFRAMES[key] for key in timeframes if key in TIMEFRAMES}
    elif selected_day != now.date() or now.time() > time(15, 31):
        active = TIMEFRAMES.copy()
    else:
        active = get_active_pattern_timeframes(now)
    if not active:
        raise ValueError("Pattern scan runs 9:15–10:00 on 5m, then 10:01–15:31 on 15m + 1h.")
    universe = load_nifty500()
    if not universe:
        raise RuntimeError("Nifty 500 EQ universe is unavailable.")
    metadata = {row["ticker"]: row for row in universe}
    tickers = list(metadata)
    total, done, alerts, matches = len(tickers) * len(active), 0, 0, []
    start, end = selected_day.isoformat(), (selected_day + timedelta(days=1)).isoformat()
    is_today = selected_day == now.date()

    for timeframe, (interval, minutes) in active.items():
        for offset in range(0, len(tickers), BATCH_SIZE):
            batch = tickers[offset:offset + BATCH_SIZE]
            prices = _download_batch(batch, interval, start, end)
            for ticker in batch:
                done += 1
                if progress_callback:
                    progress_callback(done, total)
                frame = _extract_symbol_frame(prices, ticker)
                if frame is None:
                    continue
                frame = frame[frame.index.date == selected_day]
                if is_today:
                    frame = frame[frame.index + pd.to_timedelta(minutes, unit="m") <= now]
                if frame.empty:
                    continue
                # Price and volume filters apply to each candidate signal candle.
                for signal in detect_bullish_continuations(frame):
                    if not MIN_PRICE <= float(signal["close"]) <= MAX_PRICE:
                        continue
                    info = metadata[ticker]
                    row = {"symbol": info["symbol"], "company": info.get("company", ""),
                           "timeframe": timeframe, "price": float(signal["close"]), **signal}
                    matches.append(row)
                    if send_alerts:
                        stamp = signal["signal_time"].isoformat()
                        key = f"pattern_breakout_sent:{selected_day}:{row['symbol']}:{timeframe}:{stamp}"
                        if get_app_setting(key, "0") != "1":
                            try:
                                send_pattern_breakout_alert(row)
                                set_app_setting(key, "1")
                                alerts += 1
                            except Exception:
                                logger.exception("Telegram alert failed: %s %s", row["symbol"], timeframe)
    matches.sort(key=lambda x: (x["timeframe"], x["symbol"], str(x["signal_time"])))
    return {"scanned": done, "alerts": alerts, "results": matches, "timeframes": list(active)}
