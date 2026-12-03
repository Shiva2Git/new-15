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
MIN_PRICE, MAX_PRICE, MIN_VOLUME, BATCH_SIZE = 100.0, 3000.0, 10000, 40
logger = logging.getLogger(__name__)


def get_active_pattern_timeframes(moment=None):
    """15m/1h chart patterns run only after the first 15m candle has completed."""
    moment = moment or datetime.now(IST)
    current = moment.astimezone(IST).time() if moment.tzinfo else moment.time()
    if time(9, 31) <= current <= time(15, 31):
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
    """15m open-close gain pre-filter, followed by chart patterns on qualified stocks only."""
    from global_settings import get_global_settings, get_selected_timeframes
    from chart_pattern_detectors import detect_chart_patterns, is_5m_close_confirmation

    now = datetime.now(IST)
    selected_day = now.date() if trade_date is None else (
        trade_date.date() if isinstance(trade_date, datetime) else
        trade_date if isinstance(trade_date, date) else date.fromisoformat(str(trade_date))
    )
    if selected_day.weekday() >= 5:
        raise ValueError("Selected date is a weekend; choose an NSE trading day.")
    if selected_day > now.date():
        raise ValueError("Future dates cannot be scanned.")

    names = list(timeframes) if timeframes is not None else list(get_selected_timeframes())
    active = {tf: TIMEFRAMES[tf] for tf in names if tf in {"15m", "1h"}}
    if not active:
        raise ValueError("Enable 15m and/or 1h chart-pattern analysis in Global Settings.")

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
            "results": [], "shortlisted_stocks": [], "timeframes": list(active),
            "status": "waiting_for_first_completed_15m_candle",
        }

    def only_completed(frame, minutes):
        if frame is None or frame.empty:
            return None
        frame = frame[frame.index.date == selected_day]
        if is_today:
            frame = frame[frame.index + pd.to_timedelta(minutes, unit="m") <= now]
        return frame

    def record(ticker, tf, signal):
        nonlocal alerts
        if not MIN_PRICE <= float(signal["close"]) <= MAX_PRICE:
            return
        info = metadata[ticker]
        row = {
            "symbol": info["symbol"], "company": info.get("company", ""),
            "timeframe": tf, "price": float(signal["close"]), **signal,
        }
        matches.append(row)
        if send_alerts:
            stamp = signal["signal_time"].isoformat()
            key = f"chart_pattern_sent:{selected_day}:{row['symbol']}:{tf}:{row['pattern']}:{stamp}"
            if get_app_setting(key, "0") != "1":
                try:
                    send_pattern_breakout_alert(row)
                    set_app_setting(key, "1")
                    alerts += 1
                except Exception:
                    logger.exception("Telegram chart-pattern alert failed: %s %s", row["symbol"], tf)

    total = len(tickers) * (1 + len(active))
    done = gain_checked = 0
    alerts = 0
    matches = []
    shortlisted = []
    pattern_scan_after = gain_scan_after

    for offset in range(0, len(tickers), BATCH_SIZE):
        batch = tickers[offset:offset + BATCH_SIZE]

        # Stage 1: scan every stock's latest completed 15m candle using OPEN -> CLOSE only.
        gain_data = _download_batch(batch, "15m", start, end)
        candidates = []
        for ticker in batch:
            gain_frame = only_completed(_extract_symbol_frame(gain_data, ticker), 15)
            gain_checked += 1
            done += 1
            if progress_callback:
                progress_callback(done, total)
            if gain_frame is None or gain_frame.empty:
                continue
            gain_frame = gain_frame[gain_frame.index >= gain_scan_after.replace(minute=15, second=0)]
            if gain_frame.empty:
                continue
            candle = gain_frame.iloc[-1]
            candle_start = gain_frame.index[-1]
            candle_end = candle_start + timedelta(minutes=15)
            candle_open = float(candle["Open"])
            candle_close = float(candle["Close"])
            if candle_open <= 0:
                continue
            gain_pct = ((candle_close - candle_open) / candle_open) * 100.0
            if not minimum <= gain_pct <= maximum:
                continue
            shortlisted.append({
                "symbol": metadata[ticker]["symbol"],
                "company": metadata[ticker].get("company", ""),
                "candle_time": candle_start.isoformat(timespec="minutes"),
                "candle_end": candle_end.isoformat(timespec="minutes"),
                "open": round(candle_open, 2),
                "close": round(candle_close, 2),
                "gain_pct": round(gain_pct, 4),
            })
            candidates.append(ticker)

        # Stage 2: download chart/confirmation candles only for stocks passing Stage 1.
        if not candidates:
            continue
        five_data = _download_batch(candidates, "5m", start, end)
        ref_data = {
            tf: (gain_data if tf == "15m" else _download_batch(candidates, TIMEFRAMES[tf][0], start, end))
            for tf in active
        }

        for ticker in candidates:
            five = only_completed(_extract_symbol_frame(five_data, ticker), 5)
            if five is None or five.empty:
                continue
            five_rows = five.reset_index()

            for tf in active:
                done += 1
                if progress_callback:
                    progress_callback(done, total)
                ref = only_completed(_extract_symbol_frame(ref_data[tf], ticker), TIMEFRAMES[tf][1])
                if ref is None or ref.empty:
                    continue

                try:
                    from database import save_pattern_reference_state
                    save_pattern_reference_state(metadata[ticker]["symbol"], tf, selected_day, ref.iloc[-1])
                except Exception:
                    logger.exception("Could not persist %s reference candle for %s", tf, ticker)

                for setup in detect_chart_patterns(ref):
                    setup_end = setup["setup_time"] + pd.Timedelta(minutes=TIMEFRAMES[tf][1])
                    if setup_end <= pattern_scan_after:
                        continue
                    eligible = five_rows[five_rows["Datetime"] >= setup_end]
                    for _, candle in eligible.iterrows():
                        close = float(candle["Close"])
                        volume = int(float(candle["Volume"] or 0))
                        if is_5m_close_confirmation(
                            close, setup["reference_close_1"], setup["reference_close_2"]
                        ) and volume >= MIN_VOLUME:
                            stamp = candle["Datetime"]
                            if hasattr(stamp, "to_pydatetime"):
                                stamp = stamp.to_pydatetime()
                            record(ticker, tf, {
                                **setup,
                                "pattern": setup["pattern"] + " · confirmed by 5m close above both reference closes",
                                "confirmation_timeframe": "5m",
                                "confirmation_close": close,
                                "signal_time": stamp,
                                "entry_reference": close,
                                "volume": volume,
                                "open": float(candle["Open"]),
                                "high": float(candle["High"]),
                                "low": float(candle["Low"]),
                                "close": close,
                            })
                            break

    matches.sort(key=lambda x: (x["timeframe"], x["symbol"], str(x["signal_time"])))
    if progress_callback:
        progress_callback(total, total)
    return {
        "scanned": gain_checked,
        "pattern_stock_checks": max(0, done - gain_checked),
        "gain_checked": gain_checked,
        "shortlisted": len(shortlisted),
        "shortlisted_stocks": shortlisted,
        "alerts": alerts,
        "results": matches,
        "timeframes": list(active),
        "status": "success",
    }
