import html
import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import get_app_setting, set_app_setting
from scanner import load_nifty500, MIN_PRICE, MAX_PRICE
from telegram_alerts import send_pattern_breakout_alert

IST = ZoneInfo("Asia/Kolkata")
TIMEFRAMES = {"5m": ("5m", 5), "15m": ("15m", 15), "1h": ("60m", 60)}
MIN_VOLUME = 10000
logger = logging.getLogger(__name__)


def _extract_symbol_frame(data, ticker):
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        level = next((i for i in range(data.columns.nlevels)
                      if ticker in data.columns.get_level_values(i)), None)
        if level is None:
            return None
        data = data.xs(ticker, axis=1, level=level)
    required = ["Open", "High", "Low", "Close", "Volume"]
    if any(col not in data.columns for col in required):
        return None
    frame = data[required].dropna().copy()
    if frame.empty:
        return None
    index = pd.to_datetime(frame.index)
    frame.index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    return frame.sort_index()


def detect_bullish_continuation(frame):
    """Impulse, 1-3 small pullback/consolidation candles, then confirmed bullish close breakout."""
    if frame is None or len(frame) < 3:
        return None
    rows = frame.iloc[-5:].reset_index()
    if len(rows) < 3:
        return None
    signal = rows.iloc[-1]
    op, high, low, close, volume = (float(signal[k]) for k in ("Open", "High", "Low", "Close", "Volume"))
    if close <= op or close <= 0 or volume <= MIN_VOLUME:
        return None
    for consolidation_count in (1, 2, 3):
        impulse_index = len(rows) - consolidation_count - 2
        if impulse_index < 0:
            continue
        impulse = rows.iloc[impulse_index]
        consolidation = rows.iloc[impulse_index + 1: -1]
        impulse_body = float(impulse["Close"]) - float(impulse["Open"])
        if impulse_body <= 0:
            continue
        impulse_range = max(float(impulse["High"]) - float(impulse["Low"]), 0.01)
        if impulse_body < impulse_range * 0.45:
            continue
        body_limit = impulse_body * 0.75
        small_candles = True
        for _, candle in consolidation.iterrows():
            candle_range = float(candle["High"]) - float(candle["Low"])
            if candle_range > body_limit:
                small_candles = False
                break
        if not small_candles:
            continue
        breakout_level = float(consolidation["High"].max())
        if close > breakout_level and high >= close:
            return {
                "pattern": f"Bullish impulse + {consolidation_count}-candle consolidation breakout",
                "breakout_level": breakout_level,
                "entry_reference": close,
                "volume": int(volume),
                "signal_time": signal["Datetime"].to_pydatetime() if hasattr(signal["Datetime"], "to_pydatetime") else signal["Datetime"],
                "impulse_time": rows.iloc[impulse_index]["Datetime"],
                "consolidation_high": breakout_level,
                "stop_reference": float(consolidation["Low"].min()),
            }
    return None


def _download_batch(tickers, interval, start, end):
    try:
        return yf.download(
            tickers=tickers, start=start, end=end, interval=interval,
            group_by="ticker", auto_adjust=False, prepost=False,
            progress=False, threads=min(4, len(tickers)), timeout=25,
        )
    except Exception:
        logger.exception("Pattern scan download failed for %s", interval)
        return None


def scan_bullish_patterns():
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (time(9, 15) <= now.time() <= time(15, 31)):
        return {"scanned": 0, "alerts": 0}
    universe = load_nifty500()
    sent = 0
    scanned = 0
    start = now.date().isoformat()
    end = (now.date() + timedelta(days=1)).isoformat()
    for timeframe, (interval, minutes) in TIMEFRAMES.items():
        tickers = [item["ticker"] for item in universe]
        metadata = {item["ticker"]: item for item in universe}
        for offset in range(0, len(tickers), 20):
            batch = tickers[offset:offset + 20]
            prices = _download_batch(batch, interval, start, end)
            if prices is None or prices.empty:
                scanned += len(batch)
                continue
            for ticker in batch:
                scanned += 1
                frame = _extract_symbol_frame(prices, ticker)
                if frame is None:
                    continue
                # Yahoo timestamps are candle starts; only inspect fully closed bars.
                frame = frame[frame.index + pd.to_timedelta(minutes, unit="m") <= now]
                frame = frame[frame.index.date == now.date()]
                if frame.empty:
                    continue
                latest = frame.iloc[-1]
                price = float(latest["Close"])
                if not MIN_PRICE <= price <= MAX_PRICE:
                    continue
                signal = detect_bullish_continuation(frame)
                if not signal:
                    continue
                symbol = metadata[ticker]["symbol"]
                signal_time = signal["signal_time"]
                stamp = signal_time.isoformat() if hasattr(signal_time, "isoformat") else str(signal_time)
                dedupe_key = f"pattern_breakout_sent:{now.date()}:{symbol}:{timeframe}:{stamp}"
                if get_app_setting(dedupe_key, "0") == "1":
                    continue
                alert = {
                    "symbol": symbol,
                    "company": metadata[ticker]["company"],
                    "timeframe": timeframe,
                    "price": price,
                    **signal,
                }
                try:
                    send_pattern_breakout_alert(alert)
                    set_app_setting(dedupe_key, "1")
                    sent += 1
                except Exception:
                    logger.exception("Telegram pattern alert failed for %s %s", symbol, timeframe)
    return {"scanned": scanned, "alerts": sent}
