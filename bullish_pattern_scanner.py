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
    """Selected 5m pattern scans and/or higher-timeframe close levels confirmed by later 5m closes."""
    from global_settings import get_selected_timeframes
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
    active = {tf: TIMEFRAMES[tf] for tf in names if tf in TIMEFRAMES}
    if not active:
        raise ValueError("Select at least one timeframe in Global Settings.")
    universe = load_nifty500()
    if not universe:
        raise RuntimeError("Nifty 500 EQ universe is unavailable.")
    metadata = {row["ticker"]: row for row in universe}
    tickers = list(metadata)
    need_5m = "5m" in active or any(tf in active for tf in ("15m","1h"))
    total = len(tickers) * len(active)
    done, alerts, matches = 0, 0, []
    start, end = selected_day.isoformat(), (selected_day + timedelta(days=1)).isoformat()
    is_today = selected_day == now.date()

    def only_completed(frame, minutes):
        if frame is None:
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
        row = {"symbol":info["symbol"],"company":info.get("company",""),"timeframe":tf,
               "price":float(signal["close"]),**signal}
        matches.append(row)
        if send_alerts:
            stamp = signal["signal_time"].isoformat()
            key = f"pattern_breakout_sent:{selected_day}:{row['symbol']}:{tf}:{stamp}"
            if get_app_setting(key,"0") != "1":
                try:
                    send_pattern_breakout_alert(row)
                    set_app_setting(key,"1")
                    alerts += 1
                except Exception:
                    logger.exception("Telegram alert failed: %s %s",row["symbol"],tf)

    for offset in range(0,len(tickers),BATCH_SIZE):
        batch=tickers[offset:offset+BATCH_SIZE]
        five_data=_download_batch(batch,"5m",start,end) if need_5m else None
        ref_data={}
        for tf in active:
            if tf != "5m":
                ref_data[tf]=_download_batch(batch,TIMEFRAMES[tf][0],start,end)
        for ticker in batch:
            five=only_completed(_extract_symbol_frame(five_data,ticker),5) if need_5m else None
            if "5m" in active:
                done+=1
                if progress_callback: progress_callback(done,total)
                for signal in detect_bullish_continuations(five):
                    record(ticker,"5m",signal)
            for tf in active:
                if tf=="5m": continue
                done+=1
                if progress_callback: progress_callback(done,total)
                ref=only_completed(_extract_symbol_frame(ref_data[tf],ticker),TIMEFRAMES[tf][1])
                if ref is None or ref.empty or five is None or five.empty: continue
                # Persist the latest completed reference candle so state survives scheduler restarts.
                latest=ref.iloc[-1]
                try:
                    from database import save_pattern_reference_state
                    save_pattern_reference_state(metadata[ticker]["symbol"],tf,selected_day,latest)
                except Exception:
                    logger.exception("Could not persist %s reference candle for %s",tf,ticker)
                refs=ref.reset_index()
                five_rows=five.reset_index()
                for _,reference in refs.iterrows():
                    ref_time=reference["Datetime"]
                    level=float(reference["Close"])
                    eligible=five_rows[five_rows["Datetime"] >= ref_time+pd.Timedelta(minutes=TIMEFRAMES[tf][1])]
                    if eligible.empty: continue
                    before = five_rows[five_rows["Datetime"] < ref_time + pd.Timedelta(minutes=TIMEFRAMES[tf][1])]
                    previous = float(before.iloc[-1]["Close"]) if not before.empty else level
                    for _,candle in eligible.iterrows():
                        close=float(candle["Close"])
                        volume=int(candle["Volume"] or 0)
                        if close>level and previous<=level and volume>MIN_VOLUME:
                            stamp=candle["Datetime"]
                            if hasattr(stamp,"to_pydatetime"): stamp=stamp.to_pydatetime()
                            record(ticker,tf,{
                                "pattern":f"{tf} candle close breakout confirmed by 5m close",
                                "breakout_level":level,"reference_close":level,"reference_time":ref_time,
                                "entry_reference":close,"volume":volume,"signal_time":stamp,
                                "open":float(candle["Open"]),"high":float(candle["High"]),
                                "low":float(candle["Low"]),"close":close,"stop_reference":float(candle["Low"]),
                            })
                            break
                        previous=close
    matches.sort(key=lambda x:(x["timeframe"],x["symbol"],str(x["signal_time"])))
    return {"scanned":done,"alerts":alerts,"results":matches,"timeframes":list(active)}
