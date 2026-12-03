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


def _match_three_candle_window(rows):
    """Match one strong bullish impulse followed by two tight candles near its high."""
    if rows is None or len(rows) != 3:
        return None

    candles = []
    for _, candle in rows.iterrows():
        op, high, low, close = (float(candle[k]) for k in ("Open", "High", "Low", "Close"))
        values = (op, high, low, close)
        if not all(pd.notna(value) for value in values):
            return None
        if low <= 0 or high <= low or not low <= min(op, close) <= max(op, close) <= high:
            return None

        body = abs(close - op)
        candle_range = high - low
        upper_wick = high - max(op, close)
        lower_wick = min(op, close) - low
        candles.append({
            "open": op, "high": high, "low": low, "close": close,
            "body": body, "range": candle_range,
            "upper_wick": upper_wick, "lower_wick": lower_wick,
        })

    first, second, third = candles
    impulse_body = first["body"]
    if impulse_body <= 0:
        return None

    # Candle 1 must be a clear bullish impulse with no oversized wick.
    if first["close"] <= first["open"] or impulse_body < first["range"] * 0.60:
        return None
    if first["upper_wick"] > impulse_body * 0.18:
        return None
    if first["lower_wick"] > impulse_body * 0.30:
        return None

    # Candles 2 and 3 may be green, red or doji. Judge compactness and wick
    # size against both the impulse and each candle's own range.
    for pause in (second, third):
        if pause["body"] > impulse_body * 0.30:
            return None
        if pause["range"] > impulse_body * 0.45:
            return None
        max_wick = min(impulse_body * 0.18, pause["range"] * 0.50)
        if pause["upper_wick"] > max_wick or pause["lower_wick"] > max_wick:
            return None

    # Both pause candles must hold in the upper half of the impulse body.
    upper_half_floor = first["open"] + impulse_body * 0.50
    for pause in (second, third):
        if pause["low"] < upper_half_floor:
            return None
        body_mid = (pause["open"] + pause["close"]) / 2
        if body_mid < first["open"] + impulse_body * 0.60:
            return None
        # Reject pause candles that extend too far beyond the impulse high.
        if pause["high"] > first["high"] + impulse_body * 0.20:
            return None

    # The two pause candles should form one compact base, not two separated moves.
    gap = max(0.0, max(second["low"], third["low"]) - min(second["high"], third["high"]))
    if gap > impulse_body * 0.15:
        return None

    stamp = rows.index[-1]
    if hasattr(stamp, "to_pydatetime"):
        stamp = stamp.to_pydatetime()
    return {
        "pattern": "Bullish impulse + two-candle compact upper-range base",
        "signal_time": stamp,
        "entry_reference": third["close"],
        "breakout_level": first["close"],
        "stop_reference": min(first["low"], second["low"], third["low"]),
        "reference_candle_1_time": rows.index[0],
        "reference_candle_2_time": rows.index[1],
        "setup_time": stamp,
        "open": third["open"], "high": third["high"], "low": third["low"],
        "close": third["close"], "volume": int(float(rows.iloc[2]["Volume"] or 0)),
        "first_candle": {k: first[k] for k in ("open", "high", "low", "close", "upper_wick", "lower_wick")},
        "second_candle": {k: second[k] for k in ("open", "high", "low", "close", "upper_wick", "lower_wick")},
        "third_candle": {k: third[k] for k in ("open", "high", "low", "close", "upper_wick", "lower_wick")},
    }

def detect_three_candle_pattern(frame):
    """Compatibility helper: check the latest three completed candles only."""
    if frame is None or len(frame) < 3:
        return None
    return _match_three_candle_window(frame.iloc[-3:])


def detect_three_candle_patterns(frame):
    """Find every consecutive three-candle match in the supplied session."""
    if frame is None or len(frame) < 3:
        return []
    matches = []
    for end in range(2, len(frame)):
        setup = _match_three_candle_window(frame.iloc[end - 2:end + 1])
        if setup:
            matches.append(setup)
    return matches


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
    """Scan every Nifty500 EQ stock for every three-candle match on the selected timeframe."""
    from global_settings import get_selected_timeframes, TIMEFRAME_MINUTES, YFINANCE_INTERVALS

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
