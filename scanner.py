import logging
from pathlib import Path
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
UNIVERSE_FILE = Path(__file__).resolve().parent / "nifty500.csv"
MIN_PRICE = 50.0
MAX_PRICE = 3000.0
MIN_GAIN_PCT = 3.5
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

def first_candle(data, ticker):
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        ticker_level = next((level for level in range(data.columns.nlevels) if ticker in data.columns.get_level_values(level)), None)
        if ticker_level is None:
            return None
        data = data.xs(ticker, axis=1, level=ticker_level)
    data = data.dropna(subset=["Open", "High", "Low", "Close"])
    if data.empty:
        return None
    index = pd.to_datetime(data.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    data = data.copy()
    data.index = index
    today = datetime.now(IST).date()
    data = data[data.index.date == today]
    data = data[(data.index.time >= time(9, 15)) & (data.index.time < time(9, 30))]
    return (data.iloc[0], data.index[0]) if not data.empty else None

def scan_nifty500(progress_callback=None):
    if datetime.now(IST).time() < time(9, 31):
        raise RuntimeError("The first 15-minute candle is not complete. Scan after 9:31 AM IST.")
    universe = load_nifty500()
    tickers = [x["ticker"] for x in universe]
    metadata = {x["ticker"]: x for x in universe}
    results = []
    scanned = 0
    for offset in range(0, len(tickers), 40):
        batch = tickers[offset:offset + 40]
        try:
            prices = yf.download(
                tickers=batch, period="2d", interval="15m", group_by="ticker",
                auto_adjust=False, progress=False, threads=True, timeout=25
            )
        except Exception:
            logger.exception("Yahoo Finance batch download failed")
            scanned += len(batch)
            if progress_callback:
                progress_callback(scanned, len(tickers))
            continue
        for ticker in batch:
            found = first_candle(prices, ticker)
            scanned += 1
            if found:
                candle, candle_time = found
                try:
                    op, close = float(candle["Open"]), float(candle["Close"])
                    gain = ((close - op) / op) * 100 if op > 0 else -999
                    if MIN_PRICE <= close <= MAX_PRICE and gain >= MIN_GAIN_PCT:
                        item = metadata[ticker]
                        results.append({
                            "symbol": item["symbol"], "company": item["company"],
                            "candle_time": candle_time.isoformat(),
                            "open": op, "high": float(candle["High"]),
                            "low": float(candle["Low"]), "close": close,
                            "volume": int(candle.get("Volume", 0) or 0),
                            "gain_pct": round(gain, 3)
                        })
                except (TypeError, ValueError, KeyError):
                    logger.exception("Invalid candle: %s", ticker)
            if progress_callback and (scanned % 10 == 0 or scanned == len(tickers)):
                progress_callback(scanned, len(tickers))
    results.sort(key=lambda x: x["gain_pct"], reverse=True)
    return results, scanned
