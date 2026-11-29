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

    angelone_rows = {}
    yahoo_fallback_tickers = set(tickers)
    angelone_enabled = False
    try:
        from constant import angelone_configured
        angelone_enabled = bool(angelone_configured())
    except Exception:
        logger.exception("Could not determine Angel One configuration")

    if angelone_enabled:
        try:
            from angelone_provider import get_historical_candles, get_nse_eq_token_map
            token_map = get_nse_eq_token_map([item["symbol"] for item in universe])
            angel_interval = {"5m": "FIVE_MINUTE", "15m": "FIFTEEN_MINUTE", "1h": "ONE_HOUR"}[timeframe]
            from_time = f"{start_date} 09:15"
            to_time = f"{target_date.isoformat()} 15:30"
            for ticker in tickers:
                symbol = metadata[ticker]["symbol"]
                token = token_map.get(symbol)
                if token:
                    try:
                        raw = get_historical_candles(symbol, token, angel_interval, from_time, to_time)
                        rows = []
                        for row in raw or []:
                            if len(row) < 6:
                                continue
                            stamp = pd.Timestamp(row[0])
                            stamp = stamp.tz_localize(IST) if stamp.tzinfo is None else stamp.tz_convert(IST)
                            rows.append({
                                "Open": float(row[1]), "High": float(row[2]),
                                "Low": float(row[3]), "Close": float(row[4]),
                                "Volume": int(float(row[5] or 0)),
                            } | {"timestamp": stamp})
                        if rows:
                            frame = pd.DataFrame(rows).set_index("timestamp").sort_index()
                            found = first_candle(frame, ticker, target_date, timeframe_minutes)
                            if found:
                                angelone_rows[ticker] = found
                                yahoo_fallback_tickers.discard(ticker)
                    except Exception as exc:
                        logger.warning("Angel One scan failed for %s; Yahoo Finance fallback will be used: %s", symbol, exc)
                if progress_callback:
                    progress_callback(len(angelone_rows), len(tickers))
        except Exception:
            logger.exception("Angel One primary scan setup failed; falling back to Yahoo Finance")

    yahoo_prices = None
    if yahoo_fallback_tickers:
        fallback_list = [ticker for ticker in tickers if ticker in yahoo_fallback_tickers]
        for offset in range(0, len(fallback_list), 40):
            batch = fallback_list[offset:offset + 40]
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
                    threads=True,
                    timeout=25
                )
                if prices is not None and not prices.empty:
                    if yahoo_prices is None:
                        yahoo_prices = {}
                    for ticker in batch:
                        found = first_candle(prices, ticker, target_date, timeframe_minutes)
                        if found:
                            yahoo_prices[ticker] = found
            except Exception:
                logger.exception("Yahoo Finance fallback batch failed for %s", target_date)

    for ticker in tickers:
        found = angelone_rows.get(ticker) or (yahoo_prices or {}).get(ticker)
        scanned += 1
        if found:
            candle, candle_time = found
            try:
                op = float(candle["Open"])
                close = float(candle["Close"])
                gain = calculate_candle_gain(candle, gain_mode)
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
                        "gain_pct": round(gain, 3),
                        "gain_mode": gain_mode,
                        "analysis_timeframe": timeframe,
                        "min_gain_pct": float(min_gain_pct),
                        "max_gain_pct": float(max_gain_pct),
                        "data_source": "Angel One SmartAPI" if ticker in angelone_rows else "Yahoo Finance fallback",
                    })
            except (TypeError, ValueError, KeyError):
                logger.exception("Invalid candle: %s", ticker)
        if progress_callback and (scanned % 10 == 0 or scanned == len(tickers)):
            progress_callback(scanned, len(tickers))

    results.sort(key=lambda item: item["gain_pct"], reverse=True)
    return results, scanned
