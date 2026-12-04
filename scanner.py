import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from pattern_detector import detect_bullish_impulse_pause
from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
UNIVERSE_FILE = Path(__file__).resolve().parent / "nifty.csv"
MIN_PRICE = 150.0
MAX_PRICE = 3000.0
MIN_VOLUME = 20000
MAX_HISTORY_DAYS = 59
logger = logging.getLogger(__name__)


def load_stock_universe():
    if not UNIVERSE_FILE.exists():
        raise FileNotFoundError(f"Required stock universe file not found: {UNIVERSE_FILE}")
    frame = pd.read_csv(UNIVERSE_FILE)
    frame.columns = [str(column).strip().upper() for column in frame.columns]
    if not {"SYMBOL", "SERIES"}.issubset(frame.columns):
        raise ValueError("nifty.csv must contain SYMBOL and SERIES columns")
    frame = frame.dropna(subset=["SYMBOL", "SERIES"]).copy()
    frame["SERIES"] = frame["SERIES"].astype(str).str.strip().str.upper()
    frame = frame[frame["SERIES"] == "EQ"].copy()
    frame["symbol"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
    frame = frame[frame["symbol"] != ""]
    name_col = next((c for c in ("NAME OF COMPANY", "COMPANY NAME") if c in frame.columns), None)
    frame["company"] = frame[name_col].fillna("").astype(str) if name_col else ""
    frame["ticker"] = frame["symbol"] + ".NS"
    return frame[["symbol", "company", "ticker"]].drop_duplicates("symbol").to_dict("records")


def _extract_ticker_frame(data, ticker):
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        for level in range(data.columns.nlevels):
            if ticker in data.columns.get_level_values(level):
                data = data.xs(ticker, axis=1, level=level)
                break
        else:
            return pd.DataFrame()
    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(column in data.columns for column in required):
        return pd.DataFrame()
    frame = data[required].copy().dropna(subset=["Open", "High", "Low", "Close"])
    index = pd.to_datetime(frame.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    frame.index = index
    return frame


def get_completed_15m_candles(frame, trade_date, now=None):
    if frame is None or frame.empty:
        return frame.iloc[0:0] if frame is not None else pd.DataFrame()
    now = now or datetime.now(IST)
    day = frame[frame.index.date == trade_date].copy()
    day = day[(day.index.time >= datetime.strptime("09:15", "%H:%M").time()) &
              (day.index.time < datetime.strptime("15:30", "%H:%M").time())]
    day = day[day.index + pd.Timedelta(minutes=15) <= now]
    return day.sort_index()


def scan_nifty_patterns(trade_date=None, progress_callback=None):
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a datetime.date value")
    if trade_date > now.date():
        raise ValueError("Future dates cannot be scanned.")
    oldest = now.date() - timedelta(days=MAX_HISTORY_DAYS)
    if trade_date < oldest:
        raise ValueError(f"Yahoo Finance 15-minute history is limited. Choose {oldest.isoformat()} or later.")

    settings = get_global_settings()
    universe = load_stock_universe()
    tickers = [item["ticker"] for item in universe]
    metadata = {item["ticker"]: item for item in universe}
    start = trade_date.isoformat()
    end = (trade_date + timedelta(days=1)).isoformat()
    matches, scanned, errors = [], 0, []
    rejection_counts = {}

    for offset in range(0, len(tickers), 20):
        batch = tickers[offset:offset + 20]
        try:
            downloaded = yf.download(
                tickers=batch, start=start, end=end, interval="15m",
                group_by="ticker", auto_adjust=False, prepost=False,
                progress=False, threads=min(4, len(batch)), timeout=25,
            )
        except Exception as exc:
            logger.exception("15-minute download failed for batch")
            errors.append(f"Batch {offset // 20 + 1}: {exc}")
            scanned += len(batch)
            if progress_callback:
                progress_callback(scanned, len(tickers))
            continue

        for ticker in batch:
            scanned += 1
            if progress_callback and (scanned % 10 == 0 or scanned == len(tickers)):
                progress_callback(scanned, len(tickers))
            try:
                frame = _extract_ticker_frame(downloaded, ticker)
                candles = get_completed_15m_candles(frame, trade_date, now if trade_date == now.date() else
                    datetime.combine(trade_date, datetime.max.time(), tzinfo=IST))
                if len(candles) < 3:
                    continue
                item = metadata[ticker]
                ticker_matches = []
                for end_index in range(3, len(candles) + 1):
                    three = candles.iloc[end_index - 3:end_index]
                    third = three.iloc[-1]
                    close = float(third["Close"])
                    volume = int(third["Volume"]) if pd.notna(third["Volume"]) else 0
                    if not (MIN_PRICE <= close <= MAX_PRICE) or volume <= MIN_VOLUME:
                        continue
                    detection = detect_bullish_impulse_pause(
                        three,
                        impulse_min_body_to_range=settings["impulse_min_body_to_range"],
                        impulse_max_each_wick_to_range=settings["impulse_max_each_wick_to_range"],
                        pause_max_body_to_range=settings["pause_max_body_to_range"],
                        pause_max_each_wick_to_range=settings["pause_max_each_wick_to_range"],
                    )
                    if not detection["matched"]:
                        code = detection.get("rejection_code", "OTHER_REJECTION")
                        rejection_counts[code] = rejection_counts.get(code, 0) + 1
                        continue
                    records = [{
                        "timestamp": timestamp.isoformat(),
                        "open": float(candle["Open"]), "high": float(candle["High"]),
                        "low": float(candle["Low"]), "close": float(candle["Close"]),
                        "volume": int(candle["Volume"]) if pd.notna(candle["Volume"]) else 0,
                    } for timestamp, candle in three.iterrows()]
                    ticker_matches.append({
                        "symbol": item["symbol"], "company": item["company"],
                        "trade_date": trade_date.isoformat(),
                        "signal_time": three.index[-1].isoformat(),
                        "price": close, "volume": volume,
                        "pattern": "Bullish impulse + two candles holding above 0.5 Fib",
                        "fib_0_5": detection.get("fib_0_5"),
                        "candle_directions": detection.get("candle_directions", []),
                        "candles": records, "metrics": detection.get("metrics", []),
                    })
                if ticker_matches:
                    matches.append(ticker_matches[-1])
            except Exception as exc:
                logger.exception("Could not evaluate %s", ticker)
                errors.append(f"{ticker}: {exc}")
    matches.sort(key=lambda row: row["volume"], reverse=True)
    return {
        "matches": matches,
        "scanned": scanned,
        "universe_count": len(tickers),
        "errors": errors,
        "rejection_counts": rejection_counts,
    }


def fetch_pattern_chart(symbol, trade_date):
    trade_date = date.fromisoformat(trade_date) if isinstance(trade_date, str) else trade_date
    data = yf.download(
        f"{str(symbol).upper()}.NS",
        start=trade_date.isoformat(),
        end=(trade_date + timedelta(days=1)).isoformat(),
        interval="15m", auto_adjust=False, prepost=False,
        progress=False, threads=False, timeout=25,
    )
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    frame = data.reset_index()
    timestamp_col = "Datetime" if "Datetime" in frame.columns else "Date"
    frame = frame.rename(columns={
        timestamp_col: "timestamp", "Open": "open", "High": "high",
        "Low": "low", "Close": "close", "Volume": "volume",
    })
    frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    if frame["timestamp"].dt.tz is None:
        frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
    else:
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
    return frame
