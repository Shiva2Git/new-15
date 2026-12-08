import logging
import threading
from datetime import date, datetime, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

from database import get_pattern_breakout_daily_alerted_symbols
from global_settings import get_global_settings
from pattern_detector import detect_bullish_breakout_combinations, detect_bullish_impulse_pause

IST = ZoneInfo("Asia/Kolkata")
UNIVERSE_FILE = Path(__file__).resolve().parent / "nifty.csv"
MIN_PRICE = 150.0
MAX_PRICE = 3000.0
MIN_VOLUME = 20000
TIMEFRAME_CONFIG = {
    "5m": {"interval": "5m", "duration": pd.Timedelta(minutes=5), "max_history_days": 59, "label": "5-minute"},
    "15m": {"interval": "15m", "duration": pd.Timedelta(minutes=15), "max_history_days": 59, "label": "15-minute"},
    "1h": {"interval": "1h", "duration": pd.Timedelta(hours=1), "max_history_days": 729, "label": "1-hour"},
    "1d": {"interval": "1d", "duration": None, "max_history_days": 3650, "label": "daily"},
}
MAX_HISTORY_DAYS = 59
logger = logging.getLogger(__name__)
_SCAN_LOCK = threading.Lock()


def load_stock_universe(exclude_symbols=None):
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
    excluded = {str(symbol).strip().upper() for symbol in (exclude_symbols or set())}
    if excluded:
        frame = frame[~frame["symbol"].isin(excluded)]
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


def get_completed_candles(frame, trade_date, timeframe, now=None):
    if timeframe not in TIMEFRAME_CONFIG:
        raise ValueError("Unsupported timeframe. Choose 5m, 15m, 1h, or 1d.")
    if frame is None or frame.empty:
        return frame.iloc[0:0] if frame is not None else pd.DataFrame()
    now = now or datetime.now(IST)
    if timeframe == "1d":
        history = frame[frame.index.date <= trade_date].copy()
        session_close = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
        if trade_date == now.date() and now < session_close:
            history = history[history.index.date < trade_date]
        return history.sort_index()
    day = frame[frame.index.date == trade_date].copy()
    day = day[(day.index.time >= time(9, 15)) & (day.index.time < time(15, 30))]
    duration = TIMEFRAME_CONFIG[timeframe]["duration"]
    if timeframe == "1h":
        session_close = datetime.combine(trade_date, time(15, 30), tzinfo=IST)
        candle_ends = pd.DatetimeIndex([
            min(stamp.to_pydatetime() + duration, session_close) for stamp in day.index
        ])
        day = day[candle_ends <= now]
    else:
        day = day[day.index + duration <= now]
    return day.sort_index()


def _scan_nifty_patterns_impl(trade_date=None, progress_callback=None, timeframe="15m"):
    if timeframe not in TIMEFRAME_CONFIG:
        raise ValueError("Unsupported timeframe. Choose 5m, 15m, 1h, or 1d.")
    config = TIMEFRAME_CONFIG[timeframe]
    settings = get_global_settings()
    candle_filters = {key: settings[key] for key in (
        "impulse_min_body_to_range", "impulse_max_each_wick_to_range",
        "pause_max_body_to_range", "pause_max_each_wick_to_range",
    )}
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a datetime.date value")
    if trade_date > now.date():
        raise ValueError("Future dates cannot be scanned.")
    oldest = now.date() - timedelta(days=config["max_history_days"])
    if trade_date < oldest:
        raise ValueError(f"{config['label']} history is limited. Choose {oldest.isoformat()} or later.")

    already_alerted_symbols = get_pattern_breakout_daily_alerted_symbols(trade_date.isoformat())
    universe = load_stock_universe(exclude_symbols=already_alerted_symbols)
    tickers = [item["ticker"] for item in universe]
    metadata = {item["ticker"]: item for item in universe}
    start_date = trade_date - timedelta(days=45) if timeframe == "1d" else trade_date
    start = start_date.isoformat()
    end = (trade_date + timedelta(days=1)).isoformat()
    matches, breakout_matches, scanned, errors = [], [], 0, []
    rejection_counts = {}

    for offset in range(0, len(tickers), 20):
        batch = tickers[offset:offset + 20]
        try:
            downloaded = yf.download(
                tickers=batch, start=start, end=end, interval=config["interval"],
                group_by="ticker", auto_adjust=False, prepost=False,
                progress=False, threads=min(4, len(batch)), timeout=25,
            )
        except Exception as exc:
            logger.exception("%s download failed for batch", timeframe)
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
                historical_now = now if trade_date == now.date() else datetime.combine(
                    trade_date, time(23, 59, 59), tzinfo=IST
                )
                candles = get_completed_candles(frame, trade_date, timeframe, historical_now)
                if len(candles) < 3:
                    continue
                item = metadata[ticker]

                # Reconstruct breakout setups from completed candles on the selected
                # interval. Intraday patterns are restricted to the current session;
                # daily patterns use preceding daily bars as their setup context.
                for breakout in detect_bullish_breakout_combinations(candles, max_consolidation=5, filters=candle_filters):
                    signal_timestamp = pd.Timestamp(breakout["signal_time"])
                    if signal_timestamp.date() != trade_date:
                        continue
                    breakout_price = float(breakout["price"])
                    breakout_volume = int(breakout.get("volume", 0) or 0)
                    if not (MIN_PRICE <= breakout_price <= MAX_PRICE) or breakout_volume <= MIN_VOLUME:
                        continue
                    breakout_matches.append({
                        "symbol": item["symbol"],
                        "company": item["company"],
                        "trade_date": trade_date.isoformat(),
                        "timeframe": timeframe,
                        "timeframe_label": config["label"],
                        "signal_time": breakout["signal_time"],
                        "price": breakout_price,
                        "volume": breakout_volume,
                        "reference_price": float(breakout["reference_price"]),
                        "reference_time": breakout["reference_time"],
                        "combination": int(breakout["combination"]),
                        "impulse_count": int(breakout["impulse_count"]),
                        "consolidation_count": int(breakout["consolidation_count"]),
                        "pattern": breakout["pattern"],
                        "impulse_candles": breakout["impulse_candles"],
                        "consolidation_candles": breakout["consolidation_candles"],
                        "breakout_candle": breakout["breakout_candle"],
                    })

                three = candles.tail(3)
                if three.index[-1].date() != trade_date:
                    continue
                third = three.iloc[-1]
                close = float(third["Close"])
                volume = int(third["Volume"]) if pd.notna(third["Volume"]) else 0
                if not (MIN_PRICE <= close <= MAX_PRICE) or volume <= MIN_VOLUME:
                    continue
                detection = detect_bullish_impulse_pause(three, filters=candle_filters)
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
                matches.append({
                    "symbol": item["symbol"], "company": item["company"],
                    "trade_date": trade_date.isoformat(),
                    "timeframe": timeframe,
                    "timeframe_label": config["label"],
                    "signal_time": three.index[-1].isoformat(),
                    "price": close, "volume": volume,
                    "pattern": "Bullish candle + two smaller-body candles",
                    "candle_directions": detection.get("candle_directions", []),
                    "candles": records, "metrics": detection.get("metrics", []), "candle_filters": candle_filters,
                })
            except Exception as exc:
                logger.exception("Could not evaluate %s", ticker)
                errors.append(f"{ticker}: {exc}")
    matches.sort(key=lambda row: row["volume"], reverse=True)
    breakout_matches.sort(key=lambda row: row["volume"], reverse=True)
    return {
        "matches": matches,
        "breakout_matches": breakout_matches,
        "scanned": scanned,
        "universe_count": len(tickers),
        "excluded_after_buy_alert": len(already_alerted_symbols),
        "timeframe": timeframe,
        "timeframe_label": config["label"],
        "errors": errors,
        "rejection_counts": rejection_counts,
    }




def scan_nifty_patterns(trade_date=None, progress_callback=None, timeframe="15m"):
    """Run at most one full-universe scan in this Python process at a time."""
    if not _SCAN_LOCK.acquire(blocking=False):
        raise RuntimeError(
            "A stock-universe scan is already running. Wait for it to finish before starting another scan."
        )
    try:
        return _scan_nifty_patterns_impl(
            trade_date=trade_date,
            progress_callback=progress_callback,
            timeframe=timeframe,
        )
    finally:
        _SCAN_LOCK.release()



def fetch_pattern_chart(symbol, trade_date, timeframe="15m"):
    if timeframe not in TIMEFRAME_CONFIG:
        raise ValueError("Unsupported timeframe. Choose 5m, 15m, 1h, or 1d.")
    trade_date = date.fromisoformat(trade_date) if isinstance(trade_date, str) else trade_date
    config = TIMEFRAME_CONFIG[timeframe]
    data = yf.download(
        f"{str(symbol).upper()}.NS",
        start=trade_date.isoformat(),
        end=(trade_date + timedelta(days=1)).isoformat(),
        interval=config["interval"], auto_adjust=False, prepost=False,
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
