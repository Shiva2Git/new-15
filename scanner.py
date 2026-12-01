import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
UNIVERSE_FILE = Path(__file__).resolve().parent / "nifty500.csv"
MIN_PRICE = 100.0
MAX_PRICE = 3000.0
MIN_GAIN_PCT = 3.0
MAX_GAIN_PCT = 9.0
MAX_INTRADAY_LOOKBACK_DAYS = 60
logger = logging.getLogger(__name__)

def load_nifty500():
    if not UNIVERSE_FILE.exists():
        raise FileNotFoundError(f"Required stock universe file not found: {UNIVERSE_FILE}")
    frame = pd.read_csv(UNIVERSE_FILE)
    frame.columns = [str(column).strip().upper() for column in frame.columns]
    symbol_col = "SYMBOL" if "SYMBOL" in frame.columns else None
    series_col = "SERIES" if "SERIES" in frame.columns else None
    name_col = next((c for c in ("NAME OF COMPANY", "COMPANY NAME") if c in frame.columns), None)
    if not symbol_col or not series_col:
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns")
    frame = frame.dropna(subset=[symbol_col, series_col]).copy()
    frame[series_col] = frame[series_col].astype(str).str.strip().str.upper()
    frame = frame[frame[series_col] == "EQ"].copy()
    frame["symbol"] = frame[symbol_col].astype(str).str.strip().str.upper()
    frame = frame[frame["symbol"] != ""]
    frame["ticker"] = frame["symbol"] + ".NS"
    frame["company"] = frame[name_col].fillna("").astype(str) if name_col else ""
    return frame[["symbol", "ticker", "company"]].drop_duplicates("symbol").to_dict("records")

def first_candle(data, ticker, target_date, timeframe_minutes=15):
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        ticker_level = next(
            (level for level in range(data.columns.nlevels)
             if ticker in data.columns.get_level_values(level)),
            None
        )
        if ticker_level is None:
            return None
        data = data.xs(ticker, axis=1, level=ticker_level)
    required = ["Open", "High", "Low", "Close"]
    if any(column not in data.columns for column in required):
        return None
    data = data.dropna(subset=required)
    if data.empty:
        return None
    index = pd.to_datetime(data.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    data = data.copy()
    data.index = index
    data = data[data.index.date == target_date]
    end_minutes = 9 * 60 + 15 + int(timeframe_minutes)
    end_time = time(end_minutes // 60, end_minutes % 60)
    data = data[(data.index.time >= time(9, 15)) & (data.index.time < end_time)]
    return (data.iloc[0], data.index[0]) if not data.empty else None

def opening_timeframe_close_break_confirms(data, ticker, target_date, timeframe_minutes=15):
    """Require the 2nd or 3rd completed selected-timeframe close above the first close."""
    if data is None or data.empty:
        return False
    if isinstance(data.columns, pd.MultiIndex):
        ticker_level = next(
            (level for level in range(data.columns.nlevels)
             if ticker in data.columns.get_level_values(level)),
            None
        )
        if ticker_level is None:
            return False
        data = data.xs(ticker, axis=1, level=ticker_level)
    if "Close" not in data.columns:
        return False
    index = pd.to_datetime(data.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    frame = data.copy()
    frame.index = index
    frame = frame[frame.index.date == target_date]
    first_start = datetime.combine(target_date, time(9, 15), tzinfo=IST)
    second_start = first_start + timedelta(minutes=int(timeframe_minutes))
    third_start = second_start + timedelta(minutes=int(timeframe_minutes))
    if first_start not in frame.index:
        return False
    first_close = pd.to_numeric(frame.loc[first_start, "Close"], errors="coerce")
    if pd.isna(first_close):
        return False
    for confirmation_start in (second_start, third_start):
        if confirmation_start not in frame.index:
            continue
        confirmation_close = pd.to_numeric(frame.loc[confirmation_start, "Close"], errors="coerce")
        if pd.notna(confirmation_close) and float(confirmation_close) > float(first_close):
            return True
    return False


def opening_15m_close_break_confirms(data, ticker, target_date):
    """Backward-compatible wrapper for the original 15-minute rule."""
    return opening_timeframe_close_break_confirms(data, ticker, target_date, 15)


def is_bullish_15m_pattern(candle, max_upper_wick_to_body=0.25, max_lower_wick_to_body=0.75):
    """Bullish body with a small upper wick and a controlled lower wick."""
    try:
        op = float(candle["Open"])
        high = float(candle["High"])
        low = float(candle["Low"])
        close = float(candle["Close"])
    except (KeyError, TypeError, ValueError):
        return False
    if not all(pd.notna(value) for value in (op, high, low, close)):
        return False
    body = close - op
    if body <= 0 or high < max(op, close) or low > min(op, close):
        return False
    upper_wick = high - close
    lower_wick = op - low
    if upper_wick < 0 or lower_wick < 0:
        return False
    return (
        upper_wick <= body * float(max_upper_wick_to_body)
        and lower_wick <= body * float(max_lower_wick_to_body)
    )


def calculate_candle_gain(candle, gain_mode="open_close"):
    mode = str(gain_mode).strip().lower().replace("-", "_").replace(" ", "_")
    if mode in ("open_to_close", "open_close"):
        base = float(candle["Open"])
        numerator = float(candle["Close"]) - base
    elif mode in ("low_to_high", "low_high"):
        base = float(candle["Low"])
        numerator = float(candle["High"]) - base
    else:
        raise ValueError("gain_mode must be 'open_close' or 'low_high'.")
    return (numerator / base) * 100 if base > 0 else -999


def scan_nifty500(target_date=None, progress_callback=None, min_gain_pct=None, max_gain_pct=None, gain_mode=None, timeframe=None):
    settings = get_global_settings()
    min_gain_pct = settings["min_gain_pct"] if min_gain_pct is None else float(min_gain_pct)
    max_gain_pct = settings["max_gain_pct"] if max_gain_pct is None else float(max_gain_pct)
    gain_mode = settings["gain_mode"] if gain_mode is None else gain_mode
    timeframe = str(timeframe or settings["timeframe"]).strip().lower()
    if timeframe not in {"5m", "15m", "1h"}:
        raise ValueError("timeframe must be 5m, 15m or 1h")
    timeframe_minutes = {"5m": 5, "15m": 15, "1h": 60}[timeframe]
    interval = {"5m": "5m", "15m": "15m", "1h": "60m"}[timeframe]
    gain_mode = str(gain_mode).strip().lower().replace("-", "_").replace(" ", "_")
    if gain_mode not in ("open_close", "open_to_close", "low_high", "low_to_high"):
        raise ValueError("gain_mode must be 'open_close' or 'low_high'.")
    gain_mode = "low_high" if gain_mode in ("low_high", "low_to_high") else "open_close"
    if min_gain_pct > max_gain_pct:
        raise ValueError("Minimum gain cannot exceed maximum gain.")
    now = datetime.now(IST)
    target_date = target_date or now.date()
    if isinstance(target_date, datetime):
        target_date = target_date.date()
    if not isinstance(target_date, date):
        raise TypeError("target_date must be a datetime.date value")
    if target_date > now.date():
        raise RuntimeError("Future dates cannot be scanned.")
    opening_end_minutes = 9 * 60 + 15 + timeframe_minutes
    opening_end = time(opening_end_minutes // 60, opening_end_minutes % 60)
    if target_date == now.date() and now.time() < opening_end:
        raise RuntimeError(f"The first {timeframe} candle is not complete. Scan after {opening_end.strftime('%H:%M')} IST.")
    retention_end_minutes = 9 * 60 + 15 + (3 * timeframe_minutes)
    retention_end = time(retention_end_minutes // 60, retention_end_minutes % 60)
    if target_date == now.date() and now.time() < retention_end:
        raise RuntimeError(
            f"The third {timeframe} candle is not complete. Scan after {retention_end.strftime('%H:%M')} IST."
        )
    oldest_allowed = now.date() - timedelta(days=MAX_INTRADAY_LOOKBACK_DAYS - 1)
    if target_date < oldest_allowed:
        raise RuntimeError(
            f"Yahoo Finance {timeframe} history is limited to about {MAX_INTRADAY_LOOKBACK_DAYS} days. "
            f"Choose {oldest_allowed.isoformat()} or a later date, or view an older date already stored in SQLite."
        )

    universe = load_nifty500()
    tickers = [item["ticker"] for item in universe]
    metadata = {item["ticker"]: item for item in universe}
    results = []
    scanned = 0
    start_date = target_date.isoformat()
    end_date = (target_date + timedelta(days=1)).isoformat()

    minimum_15m_volume = int(settings["min_opening_15m_volume"])

    for offset in range(0, len(tickers), 20):
        batch = tickers[offset:offset + 20]
        try:
            prices = yf.download(
                tickers=batch,
                start=start_date,
                end=end_date,
                interval=interval,
                group_by="ticker",
                auto_adjust=False,
                prepost=False,
                progress=False,
                threads=min(4, len(batch)),
                timeout=25
            )
        except Exception:
            logger.exception("Yahoo Finance historical batch failed for %s", target_date)
            scanned += len(batch)
            if progress_callback:
                progress_callback(scanned, len(tickers))
            continue

        volume_prices = prices
        if timeframe != "15m":
            try:
                volume_prices = yf.download(tickers=batch, start=start_date, end=end_date, interval="15m", group_by="ticker", auto_adjust=False, prepost=False, progress=False, threads=min(4, len(batch)), timeout=25)
            except Exception:
                logger.exception("Yahoo Finance 15-minute volume batch failed for %s", target_date)
                volume_prices = None

        for ticker in batch:
            found = first_candle(prices, ticker, target_date, timeframe_minutes)
            volume_found = first_candle(volume_prices, ticker, target_date, 15) if volume_prices is not None else None
            scanned += 1
            if progress_callback and (scanned % 10 == 0 or scanned == len(tickers)):
                progress_callback(scanned, len(tickers))
            if found:
                candle, candle_time = found
                try:
                    op = float(candle["Open"])
                    close = float(candle["Close"])
                    gain = calculate_candle_gain(candle, gain_mode)
                    if not volume_found:
                        continue
                    if not opening_timeframe_close_break_confirms(prices, ticker, target_date, timeframe_minutes):
                        continue
                    volume_candle, _ = volume_found
                    raw_volume = volume_candle.get("Volume")
                    if pd.isna(raw_volume):
                        continue
                    opening_15m_volume = int(raw_volume)
                    if opening_15m_volume <= minimum_15m_volume:
                        continue
                    pattern_enabled = bool(settings.get("bullish_15m_pattern_enabled", True))
                    pattern_candle = volume_found[0]
                    if pattern_enabled and not is_bullish_15m_pattern(pattern_candle):
                        continue
                    if MIN_PRICE <= close <= MAX_PRICE and min_gain_pct <= gain <= max_gain_pct:
                        item = metadata[ticker]
                        results.append({
                            "symbol": item["symbol"],
                            "company": item["company"],
                            "candle_time": candle_time.isoformat(),
                            "open": op,
                            "high": float(candle["High"]),
                            "low": float(candle["Low"]),
                            "close": close,
                            "volume": int(candle.get("Volume", 0) or 0),
                            "opening_15m_volume": opening_15m_volume,
                            "bullish_15m_pattern_enabled": bool(settings.get("bullish_15m_pattern_enabled", True)),
                            "bullish_15m_pattern_passed": is_bullish_15m_pattern(pattern_candle),
                            "gain_pct": round(gain, 3),
                            "gain_mode": gain_mode,
                            "analysis_timeframe": timeframe,
                            "min_gain_pct": float(min_gain_pct),
                            "max_gain_pct": float(max_gain_pct)
                        })
                except (TypeError, ValueError, KeyError):
                    logger.exception("Invalid candle: %s", ticker)

    results.sort(key=lambda item: item["gain_pct"], reverse=True)
    return results, scanned
