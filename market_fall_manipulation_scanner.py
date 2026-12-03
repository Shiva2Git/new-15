import logging
from datetime import date, datetime, timedelta, time
from zoneinfo import ZoneInfo

import pandas as pd

from database import get_app_setting, set_app_setting
from scanner import load_nifty500
from bullish_pattern_scanner import (
    TIMEFRAMES, MIN_PRICE, MAX_PRICE, MIN_VOLUME, BATCH_SIZE,
    _download_batch, _extract_symbol_frame, _candle_record,
)

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

def _fall_setup(rows, fall_index, phase_end):
    fall = _candle_record(rows.iloc[fall_index])
    phase_rows = rows.iloc[fall_index + 1:phase_end + 1]
    phase = [_candle_record(row) for _, row in phase_rows.iterrows()]
    if fall is None or len(phase) < 2 or any(item is None for item in phase):
        return None
    phase_high = max(item["high"] for item in phase)
    phase_low = min(item["low"] for item in phase)
    def stamp(index):
        value = rows.index[index]
        return value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    return {
        "pattern": "Market Fall → Manipulation → Bullish Breakout",
        "fall_candle": fall, "fall_time": stamp(fall_index),
        "manipulation_candles": [
            {**item, "time": stamp(fall_index + n)}
            for n, item in enumerate(phase, start=1)
        ],
        "manipulation_count": len(phase),
        "manipulation_high": phase_high, "manipulation_low": phase_low,
        "breakout_level": phase_high, "stop_reference": phase_low,
    }

def detect_market_fall_breakouts(frame):
    """Find a bearish impulse, a 2+ candle compact base, and a close above its high."""
    if frame is None or len(frame) < 4:
        return []
    rows = frame.sort_index()
    matches = []
    i = 0
    while i < len(rows) - 3:
        fall = _candle_record(rows.iloc[i])
        if fall is None or fall["close"] >= fall["open"] or fall["body"] < fall["range"] * 0.50:
            i += 1
            continue
        prior = rows.iloc[max(0, i - 5):i]
        if len(prior) < 2:
            i += 1
            continue
        prior_close = float(prior.iloc[0]["Close"])
        decline = (prior_close - fall["close"]) / max(prior_close, 0.01)
        if decline < 0.012:
            i += 1
            continue
        phase_records = []
        phase_end = i
        for j in range(i + 1, len(rows)):
            candle = _candle_record(rows.iloc[j])
            if candle is None:
                break
            if len(phase_records) >= 2:
                base_low = min(x["low"] for x in phase_records)
                base_high = max(x["high"] for x in phase_records)
                if candle["close"] < base_low:
                    break
                if candle["close"] > base_high:
                    setup = _fall_setup(rows, i, phase_end)
                    if setup:
                        stamp = rows.index[j]
                        setup.update({
                            "signal_time": stamp.to_pydatetime() if hasattr(stamp, "to_pydatetime") else stamp,
                            "open": candle["open"], "high": candle["high"],
                            "low": candle["low"], "close": candle["close"],
                            "volume": int(float(rows.iloc[j]["Volume"] or 0)),
                            "entry_reference": candle["close"],
                        })
                        matches.append(setup)
                    break
            if candle["range"] > max(fall["range"] * 0.70, fall["close"] * 0.0025):
                break
            if candle["close"] < fall["low"] * 0.985:
                break
            phase_records.append(candle)
            phase_end = j
        i = max(i + 1, phase_end + 1)
    return matches

def scan_market_fall_patterns(trade_date=None, progress_callback=None, send_alerts=False, force_enabled=False):
    from global_settings import get_selected_timeframes, get_market_fall_manipulation_pattern_enabled
    if not get_market_fall_manipulation_pattern_enabled() and not force_enabled:
        selected = list(get_selected_timeframes())
        if progress_callback:
            progress_callback(0, 0)
        return {"scanned": 0, "alerts": 0, "results": [], "timeframes": selected, "status": "disabled"}
    now = datetime.now(IST)
    selected_day = now.date() if trade_date is None else (
        trade_date.date() if isinstance(trade_date, datetime) else
        trade_date if isinstance(trade_date, date) else date.fromisoformat(str(trade_date))
    )
    if selected_day.weekday() >= 5 or selected_day > now.date():
        raise ValueError("Choose a past or current NSE trading day.")
    selected = list(get_selected_timeframes())
    if len(selected) != 1 or selected[0] not in TIMEFRAMES:
        raise ValueError("Select exactly one supported timeframe in Global Settings.")
    universe = load_nifty500()
    if not universe:
        raise RuntimeError("Nifty 500 EQ universe is unavailable.")
    metadata = {row["ticker"]: row for row in universe}
    tickers = list(metadata)
    tf = selected[0]
    interval, minutes = TIMEFRAMES[tf]
    start, end = selected_day.isoformat(), (selected_day + timedelta(days=1)).isoformat()
    is_today = selected_day == now.date()
    total, done, alerts = len(tickers), 0, 0
    matches = []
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
            frame = frame[frame.index >= datetime.combine(selected_day, time(9, 15), tzinfo=IST)]
            if is_today:
                frame = frame[frame.index + pd.Timedelta(minutes=minutes) <= now]
            for setup in detect_market_fall_breakouts(frame):
                signal_end = setup["signal_time"] + timedelta(minutes=minutes)
                if is_today and signal_end > now:
                    continue
                price, volume = float(setup["close"]), int(setup.get("volume", 0) or 0)
                if not MIN_PRICE <= price <= MAX_PRICE or volume <= MIN_VOLUME:
                    continue
                info = metadata[ticker]
                row = {"symbol": info["symbol"], "company": info.get("company", ""),
                       "timeframe": tf, "price": price, **setup}
                matches.append(row)
                if send_alerts and signal_end >= now - timedelta(minutes=5):
                    key = f"market_fall_breakout_sent:{selected_day}:{row['symbol']}:{tf}:{setup['signal_time'].isoformat()}"
                    if get_app_setting(key, "0") != "1":
                        try:
                            from telegram_alerts import send_market_fall_breakout_alert
                            send_market_fall_breakout_alert(row)
                            set_app_setting(key, "1")
                            alerts += 1
                        except Exception:
                            logger.exception("Market-fall breakout alert failed for %s", row["symbol"])
    matches.sort(key=lambda item: (item["symbol"], str(item["signal_time"])))
    if progress_callback:
        progress_callback(total, total)
    return {"scanned": len(tickers), "alerts": alerts, "results": matches,
            "timeframes": selected, "status": "success"}
