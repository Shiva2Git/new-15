import logging
import time as sleep_time
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def _extract_ticker_frame(downloaded, ticker, batch_size):
    if downloaded is None or downloaded.empty:
        return pd.DataFrame()

    ticker_key = str(ticker).strip().upper()
    if isinstance(downloaded.columns, pd.MultiIndex):
        for level in range(downloaded.columns.nlevels):
            matches = [
                value for value in downloaded.columns.get_level_values(level).unique()
                if str(value).strip().upper() == ticker_key
            ]
            if matches:
                try:
                    frame = downloaded.xs(matches[0], axis=1, level=level, drop_level=True)
                    if isinstance(frame, pd.Series):
                        frame = frame.to_frame()
                    if isinstance(frame.columns, pd.MultiIndex):
                        frame.columns = frame.columns.get_level_values(-1)
                    return frame
                except (KeyError, ValueError):
                    continue
        return pd.DataFrame()

    if batch_size == 1:
        return downloaded.copy()
    return pd.DataFrame()


def normalize_yfinance_frame(frame, trade_date=None):
    if frame is None or frame.empty:
        return []

    columns = {str(column).strip().lower(): column for column in frame.columns}
    required = ("open", "high", "low", "close")
    if any(name not in columns for name in required):
        return []

    index = pd.to_datetime(frame.index)
    if index.tz is None:
        index = index.tz_localize(IST)
    else:
        index = index.tz_convert(IST)

    rows = []
    for position, timestamp in enumerate(index):
        stamp = timestamp.to_pydatetime()
        local_time = stamp.timetz().replace(tzinfo=None)
        if (trade_date is not None and stamp.date() != trade_date) or local_time < time(9, 15) or local_time >= time(15, 30):
            continue

        record = frame.iloc[position]
        try:
            values = {
                name: float(record[columns[name]])
                for name in required
            }
        except (TypeError, ValueError, KeyError):
            continue

        if any(pd.isna(value) for value in values.values()):
            continue
        volume_column = columns.get("volume")
        volume_value = record[volume_column] if volume_column else 0
        volume = 0 if pd.isna(volume_value) else int(float(volume_value))

        rows.append({
            "timestamp": stamp,
            "open": values["open"],
            "high": values["high"],
            "low": values["low"],
            "close": values["close"],
            "volume": volume,
        })

    return sorted(rows, key=lambda item: item["timestamp"])


def download_yfinance_15m_batch(symbols, trade_date, retries=2):
    if not symbols:
        return {}

    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date.")

    tickers = [f"{str(symbol).strip().upper()}.NS" for symbol in symbols]
    last_error = None
    downloaded = None

    for attempt in range(max(int(retries), 0) + 1):
        try:
            downloaded = yf.download(
                tickers=tickers,
                start=trade_date.isoformat(),
                end=(trade_date + timedelta(days=1)).isoformat(),
                interval="15m",
                group_by="ticker",
                auto_adjust=False,
                prepost=False,
                progress=False,
                threads=min(4, len(tickers)),
                timeout=30,
                multi_level_index=True,
            )
            if downloaded is not None and not downloaded.empty:
                break
            last_error = RuntimeError(
                f"Yahoo Finance returned no 15-minute data for batch starting {symbols[0]}."
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                "Yahoo Finance 15m batch failed for %s (attempt %s): %s",
                symbols[0], attempt + 1, exc,
            )
        if attempt < max(int(retries), 0):
            sleep_time.sleep(2 ** attempt)

    if downloaded is None or downloaded.empty:
        raise RuntimeError(f"Yahoo Finance download failed: {last_error}")

    results = {}
    for symbol, ticker in zip(symbols, tickers):
        ticker_frame = _extract_ticker_frame(downloaded, ticker, len(tickers))
        rows = normalize_yfinance_frame(ticker_frame, trade_date)
        if rows:
            results[str(symbol).strip().upper()] = rows
    return results


def opening_candle_gain_percent(candles):
    """Return the 09:15 candle's open-to-close gain percentage, or None."""
    opening = next(
        (
            candle for candle in candles
            if candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)
        ),
        None,
    )
    if not opening or float(opening["open"]) <= 0:
        return None
    return (float(opening["close"]) - float(opening["open"])) / float(opening["open"]) * 100.0


def is_opening_candle_gain_candidate(candles, minimum=3.0, maximum=9.0):
    """Only select stocks whose first 15-minute candle gains within the inclusive range."""
    gain = opening_candle_gain_percent(candles)
    return gain is not None and float(minimum) <= gain <= float(maximum)


def download_yfinance_5m_batch(symbols, trade_date, retries=2):
    if not symbols:
        return {}
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date.")
    tickers = [f"{str(symbol).strip().upper()}.NS" for symbol in symbols]
    last_error = None
    downloaded = None
    for attempt in range(max(int(retries), 0) + 1):
        try:
            downloaded = yf.download(
                tickers=tickers,
                start=trade_date.isoformat(),
                end=(trade_date + timedelta(days=1)).isoformat(),
                interval="5m",
                group_by="ticker",
                auto_adjust=False,
                prepost=False,
                progress=False,
                threads=min(4, len(tickers)),
                timeout=30,
                multi_level_index=True,
            )
            if downloaded is not None and not downloaded.empty:
                break
            last_error = RuntimeError("Yahoo Finance returned no 5-minute data.")
        except Exception as exc:
            last_error = exc
            logger.warning("Yahoo Finance 5m batch failed for %s: %s", symbols[0], exc)
        if attempt < max(int(retries), 0):
            sleep_time.sleep(2 ** attempt)
    if downloaded is None or downloaded.empty:
        raise RuntimeError(f"Yahoo Finance 5-minute download failed: {last_error}")
    results = {}
    for symbol, ticker in zip(symbols, tickers):
        frame = _extract_ticker_frame(downloaded, ticker, len(tickers))
        rows = normalize_yfinance_frame(frame, trade_date)
        if rows:
            results[str(symbol).strip().upper()] = rows
    return results


def download_yfinance_1h_batch(symbols, trade_date, retries=2, lookback_days=14):
    if not symbols:
        return {}
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date.")
    tickers = [f"{str(symbol).strip().upper()}.NS" for symbol in symbols]
    last_error = None
    downloaded = None
    for attempt in range(max(int(retries), 0) + 1):
        try:
            downloaded = yf.download(
                tickers=tickers,
                start=(trade_date - timedelta(days=int(lookback_days))).isoformat(),
                end=(trade_date + timedelta(days=1)).isoformat(),
                interval="60m",
                group_by="ticker",
                auto_adjust=False,
                prepost=False,
                progress=False,
                threads=min(4, len(tickers)),
                timeout=30,
                multi_level_index=True,
            )
            if downloaded is not None and not downloaded.empty:
                break
            last_error = RuntimeError("Yahoo Finance returned no 60-minute data.")
        except Exception as exc:
            last_error = exc
            logger.warning("Yahoo Finance 1h batch failed for %s: %s", symbols[0], exc)
        if attempt < max(int(retries), 0):
            sleep_time.sleep(2 ** attempt)
    if downloaded is None or downloaded.empty:
        raise RuntimeError(f"Yahoo Finance 60-minute download failed: {last_error}")
    results = {}
    for symbol, ticker in zip(symbols, tickers):
        frame = _extract_ticker_frame(downloaded, ticker, len(tickers))
        rows = normalize_yfinance_frame(frame, None)
        if rows:
            results[str(symbol).strip().upper()] = rows
    return results
