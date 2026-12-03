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
MIN_PRICE, MAX_PRICE, MIN_VOLUME, BATCH_SIZE = 150.0, 3009.0, 20000, 40
logger = logging.getLogger(__name__)


def get_active_pattern_timeframes(moment=None):
    """Return configured pattern timeframe(s) during NSE market hours."""
    from global_settings import get_selected_timeframes
    moment = moment or datetime.now(IST)
    local = moment.astimezone(IST) if moment.tzinfo else moment.replace(tzinfo=IST)
    if local.weekday() < 5 and time(9, 15) <= local.time() <= time(15, 30):
        return {tf: TIMEFRAMES[tf] for tf in get_selected_timeframes()}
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


def _candle_record(candle):
    """Normalize OHLC data without imposing arbitrary wick-size limits."""
    op, high, low, close = (float(candle[k]) for k in ("Open", "High", "Low", "Close"))
    if not all(pd.notna(v) for v in (op, high, low, close)):
        return None
    if low <= 0 or high <= low or not low <= min(op, close) <= max(op, close) <= high:
        return None
    return {"open": op, "high": high, "low": low, "close": close,
            "body": abs(close-op), "range": high-low,
            "upper_wick": high-max(op,close), "lower_wick": min(op,close)-low}


def _is_bullish_impulse(candle, previous_rows=None):
    """Identify a buyer-led expansion; a long wick by itself is not disqualifying."""
    if candle["close"] <= candle["open"] or candle["body"] <= 0:
        return False
    if candle["body"] < candle["range"] * 0.55:
        return False
    if previous_rows is not None and len(previous_rows) >= 3:
        prior_ranges = (pd.to_numeric(previous_rows["High"], errors="coerce")
                        - pd.to_numeric(previous_rows["Low"], errors="coerce")).dropna()
        if len(prior_ranges) >= 3 and candle["range"] < float(prior_ranges.tail(5).median()) * 1.25:
            return False
    return True


def _is_manipulation_candle(candle, impulse):
    """Allow green/red/doji candles and wick probes while closes defend the impulse."""
    body = impulse["body"]
    if candle["body"] > body * 0.70 or candle["range"] > body * 0.95:
        return False
    if candle["close"] < impulse["open"] + body * 0.15:
        return False
    # A close above the impulse high is breakout, not part of the pause.
    # A wick may sweep above the high and close back inside.
    if candle["close"] > impulse["high"]:
        return False
    if candle["high"] > impulse["high"] + body * 0.35:
        return False
    return True


def _build_manipulation_setup(rows, impulse_index, phase_end):
    phase = rows.iloc[impulse_index+1:phase_end+1]
    impulse = _candle_record(rows.iloc[impulse_index])
    records = [_candle_record(row) for _, row in phase.iterrows()]
    if impulse is None or len(records) < 2 or any(x is None for x in records):
        return None

    def stamp(index):
        value = rows.index[index]
        return value.to_pydatetime() if hasattr(value, "to_pydatetime") else value

    last = records[-1]
    phase_candles = [{**item, "time": stamp(impulse_index+n)}
                     for n, item in enumerate(records, start=1)]
    return {
        "pattern": f"Bullish impulse + {len(records)}-candle manipulation phase",
        "signal_time": stamp(phase_end), "entry_reference": last["close"],
        "breakout_level": max(x["high"] for x in records),
        "stop_reference": min(x["low"] for x in records),
        "reference_candle_1_time": stamp(impulse_index),
        "reference_candle_2_time": stamp(impulse_index+1),
        "impulse_time": stamp(impulse_index),
        "manipulation_start_time": stamp(impulse_index+1),
        "manipulation_end_time": stamp(phase_end),
        "setup_time": stamp(phase_end),
        "open": last["open"], "high": last["high"], "low": last["low"],
        "close": last["close"], "volume": int(float(phase.iloc[-1]["Volume"] or 0)),
        "manipulation_count": len(records), "manipulation_candles": phase_candles,
        "first_candle": impulse, "second_candle": records[0],
        "third_candle": records[1],
    }


def detect_bullish_manipulation_patterns(frame, min_manipulation=2, max_manipulation=None):
    """Find bullish impulses followed by a variable-length manipulation phase."""
    if frame is None or len(frame) < min_manipulation + 1:
        return []
    rows = frame.sort_index()
    matches = []
    index = 0
    while index < len(rows) - min_manipulation:
        impulse = _candle_record(rows.iloc[index])
        prior = rows.iloc[max(0, index-5):index]
        if impulse is None or not _is_bullish_impulse(impulse, prior):
            index += 1
            continue
        phase_end = index
        limit = len(rows) if max_manipulation is None else min(len(rows), index + max_manipulation + 1)
        for candidate_index in range(index+1, limit):
            candidate = _candle_record(rows.iloc[candidate_index])
            if candidate is None or not _is_manipulation_candle(candidate, impulse):
                break
            phase_end = candidate_index
        if phase_end - index >= min_manipulation:
            result = _build_manipulation_setup(rows, index, phase_end)
            if result:
                matches.append(result)
            index = phase_end + 1
        else:
            index += 1
    return matches


def _match_three_candle_window(rows):
    """Backward-compatible helper for exactly two manipulation candles."""
    if rows is None or len(rows) != 3:
        return None
    found = detect_bullish_manipulation_patterns(rows, min_manipulation=2, max_manipulation=2)
    return found[0] if found else None


def detect_three_candle_pattern(frame):
    """Backward-compatible helper; now detects a variable-length manipulation phase."""
    found = detect_bullish_manipulation_patterns(frame)
    return found[-1] if found else None


def detect_three_candle_patterns(frame):
    """Backward-compatible scanner entry point for variable-length patterns."""
    return detect_bullish_manipulation_patterns(frame)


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


def scan_bullish_patterns(trade_date=None, progress_callback=None, send_alerts=False, timeframes=None, force_enabled=False):
    """Scan Nifty 500 EQ stocks for bullish impulse/manipulation patterns."""
    from global_settings import (get_selected_timeframes, TIMEFRAME_MINUTES,
                                 YFINANCE_INTERVALS, get_bullish_manipulation_pattern_enabled)

    if not get_bullish_manipulation_pattern_enabled() and not force_enabled:
        selected = list(get_selected_timeframes())
        if progress_callback:
            progress_callback(0, 0)
        logger.info("Bullish manipulation pattern scanner is OFF; skipping scan.")
        return {
            "scanned": 0, "pattern_stock_checks": 0, "alerts": 0,
            "results": [], "timeframes": selected, "status": "disabled",
        }

    now = datetime.now(IST)
    selected_day = now.date() if trade_date is None else (
        trade_date.date() if isinstance(trade_date, datetime) else
        trade_date if isinstance(trade_date, date) else date.fromisoformat(str(trade_date))
    )
    if selected_day.weekday() >= 5:
        raise ValueError("Selected date is a weekend; choose an NSE trading day.")
    if selected_day > now.date():
        raise ValueError("Future dates cannot be scanned.")

    # Global Settings is the only source of truth. Ignore stale/multi-timeframe
    # arguments from older scheduler calls and scan exactly one saved timeframe.
    selected = list(get_selected_timeframes())
    if len(selected) != 1 or selected[0] not in TIMEFRAMES:
        raise ValueError("Select exactly one supported timeframe in Global Settings: 5m, 15m or 1h.")

    universe = load_nifty500()
    if not universe:
        raise RuntimeError("Nifty 500 EQ universe is unavailable.")
    metadata = {row["ticker"]: row for row in universe}
    tickers = list(metadata)
    start, end = selected_day.isoformat(), (selected_day + timedelta(days=1)).isoformat()
    is_today = selected_day == now.date()

    total = len(tickers) * len(selected)
    done = alerts = 0
    matches = []

    for tf in selected:
        interval = YFINANCE_INTERVALS[tf]
        minutes = TIMEFRAME_MINUTES[tf]
        for offset in range(0, len(tickers), BATCH_SIZE):
            batch = tickers[offset:offset + BATCH_SIZE]
            data = _download_batch(batch, interval, start, end)
            for ticker in batch:
                frame = _extract_symbol_frame(data, ticker)
                done += 1
                if progress_callback:
                    progress_callback(done, total)
                if frame is None or frame.empty:
                    continue

                frame = frame[frame.index.date == selected_day]
                session_start = datetime.combine(selected_day, time(9, 15), tzinfo=IST)
                frame = frame[frame.index >= session_start]
                if is_today:
                    frame = frame[frame.index + pd.Timedelta(minutes=minutes) <= now]
                if frame is None or len(frame) < 3:
                    continue

                setups = detect_three_candle_patterns(frame)
                for setup in setups:
                    signal_end = setup["signal_time"] + timedelta(minutes=minutes)
                    if is_today and signal_end > now:
                        continue

                    # Stock price filter applies to the completed third candle close.
                    # This keeps the universe scan broad but only accepts stocks priced ₹150–₹3009.
                    signal_price = float(setup["close"])
                    if not MIN_PRICE <= signal_price <= MAX_PRICE:
                        continue

                    # The completed third candle's volume must be strictly greater than 20,000.
                    signal_volume = int(setup.get("volume", 0) or 0)
                    if signal_volume <= MIN_VOLUME:
                        continue

                    info = metadata[ticker]
                    row = {
                        "symbol": info["symbol"], "company": info.get("company", ""),
                        "timeframe": tf, "price": signal_price,
                        "signal_end": signal_end, **setup,
                    }
                    matches.append(row)

                    # Live scheduler sends only newly completed patterns, not old historical
                    # formations discovered after an app restart or a delayed scan.
                    is_fresh_live_signal = signal_end >= now - timedelta(minutes=5)
                    if send_alerts and is_fresh_live_signal:
                        stamp = setup["signal_time"].isoformat()
                        key = f"three_candle_pattern_sent:{selected_day}:{row['symbol']}:{tf}:{stamp}"
                        if get_app_setting(key, "0") != "1":
                            try:
                                from telegram_alerts import send_three_candle_pattern_alert
                                send_three_candle_pattern_alert(row)
                                set_app_setting(key, "1")
                                alerts += 1
                            except Exception:
                                logger.exception("Telegram three-candle %s alert failed: %s", tf, row["symbol"])

    matches.sort(key=lambda x: (x["timeframe"], x["symbol"], str(x["signal_time"])))
    if progress_callback:
        progress_callback(total, total)
    return {
        "scanned": len(tickers), "pattern_stock_checks": len(tickers) * len(selected),
        "alerts": alerts, "results": matches, "timeframes": selected,
        "status": "success",
    }
