import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
MASTER_URL = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
MASTER_CACHE = Path("data/angelone_instruments.json")
REQUEST_GAP_SECONDS = 1.5
HISTORICAL_RETRIES = 1
RATE_LIMIT_COOLDOWN_SECONDS = 60
_five_minute_cache = {}
_fifteen_minute_cache = {}
_one_hour_cache = {}
_historical_cache_lock = threading.Lock()

_client = None
_client_date = None
_session_data = None
_master_map = None
_master_date = None
_client_lock = threading.Lock()
_rate_lock = threading.Lock()
_historical_request_lock = threading.Lock()
_last_historical_call = 0.0
_rate_limit_until = 0.0


def get_angelone_client():
    global _client, _client_date, _session_data
    import pyotp
    from SmartApi import SmartConnect
    from constant import get_angelone_credentials

    today = datetime.now(IST).date()
    with _client_lock:
        if _client is not None and _client_date == today:
            return _client
        credentials = get_angelone_credentials(required=True)
        client = SmartConnect(api_key=credentials["api_key"])
        session = client.generateSession(
            credentials["client_code"],
            credentials["pin"],
            pyotp.TOTP(credentials["totp_secret"]).now(),
        )
        if not session or session.get("status") is not True or not session.get("data"):
            message = (session or {}).get("message") or (session or {}).get("errorcode") or "unknown error"
            raise RuntimeError(f"Angel One login failed: {message}")
        if not session["data"].get("jwtToken"):
            raise RuntimeError("Angel One login response did not contain a JWT session token.")
        _client = client
        _client_date = today
        _session_data = session["data"]
        return _client


def _download_instrument_master():
    response = requests.get(MASTER_URL, timeout=45, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    raw = response.json()
    if not isinstance(raw, list):
        raise RuntimeError("Angel One instrument master returned an unexpected response.")
    instruments = {}
    for item in raw:
        segment = str(item.get("exch_seg", "")).strip().upper().replace("-", "_")
        symbol = str(item.get("symbol", "")).strip().upper()
        token = str(item.get("token", "")).strip()
        if segment in {"NSE", "NSE_CM", "NSECM"} and symbol.endswith("-EQ") and token:
            instruments[symbol[:-3]] = token
    MASTER_CACHE.parent.mkdir(parents=True, exist_ok=True)
    MASTER_CACHE.write_text(json.dumps(instruments), encoding="utf-8")
    return instruments


def get_nse_eq_token_map(symbols, force_refresh=False):
    global _master_map, _master_date
    today = datetime.now(IST).date()
    if force_refresh:
        _master_map = _download_instrument_master()
        _master_date = today
    elif _master_map is None or _master_date != today:
        instruments = None
        if MASTER_CACHE.exists():
            modified = datetime.fromtimestamp(MASTER_CACHE.stat().st_mtime, IST).date()
            if modified == today:
                try:
                    instruments = json.loads(MASTER_CACHE.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    instruments = None
        _master_map = instruments if isinstance(instruments, dict) else _download_instrument_master()
        _master_date = today
    requested = [str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()]
    return {symbol: _master_map[symbol] for symbol in requested if _master_map.get(symbol)}


def _wait_for_historical_slot():
    global _last_historical_call
    with _rate_lock:
        wait = REQUEST_GAP_SECONDS - (time.monotonic() - _last_historical_call)
        if wait > 0:
            time.sleep(wait)
        _last_historical_call = time.monotonic()


def _is_rate_limit_error(exc):
    message = str(exc).lower()
    return any(term in message for term in (
        "access denied", "exceeding access rate", "rate limit",
        "rate-limit", "rate-limited", "temporarily rate",
        "shared cooldown", "too many requests", "http 429",
        "http 403", "access rate", "cooldown active"
    ))


def _get_candle_data_with_retry(client, params, symbol, interval):
    global _rate_limit_until
    last_error = None
    for attempt in range(HISTORICAL_RETRIES + 1):
        try:
            with _historical_request_lock:
                cooldown = max(0.0, _rate_limit_until - time.monotonic())
                if cooldown:
                    last_error = RuntimeError(
                        f"Angel One historical API cooldown active for {interval} {symbol}; "
                        f"retry in approximately {int(cooldown) + 1} seconds."
                    )
                    break
                _wait_for_historical_slot()
                response = client.getCandleData(params)
                if not response or response.get("status") is not True:
                    message = (response or {}).get("message") or (response or {}).get("errorcode") or "empty response"
                    raise RuntimeError(f"Angel One {interval} candle request failed for {symbol}: {message}")
                return response.get("data") or []
        except Exception as exc:
            last_error = exc
            if _is_rate_limit_error(exc):
                with _rate_lock:
                    _rate_limit_until = max(
                        _rate_limit_until,
                        time.monotonic() + RATE_LIMIT_COOLDOWN_SECONDS
                    )
                break
            if attempt >= HISTORICAL_RETRIES:
                break
            time.sleep(2 ** (attempt + 1))
    if _is_rate_limit_error(last_error or RuntimeError("rate limit")):
        raise RuntimeError(
            f"Angel One historical API rate-limit cooldown for {interval} {symbol}. "
            "The request was stopped without retrying; cached candles are used when available."
        ) from last_error
    raise RuntimeError(f"Angel One {interval} candle request failed for {symbol}: {last_error}") from last_error


def get_15m_candles(symbol, symbol_token, trade_date, now=None):
    now = now or datetime.now(IST)
    local_now = now.astimezone(IST)
    bucket_minute = (local_now.minute // 15) * 15
    bucket = local_now.replace(minute=bucket_minute, second=0, microsecond=0).isoformat()
    cache_key = (str(symbol).upper(), str(symbol_token), trade_date.isoformat(), bucket)
    now_ts = time.monotonic()
    with _historical_cache_lock:
        cached = _fifteen_minute_cache.get(cache_key)
        if cached and now_ts - cached["at"] < 300:
            return cached["data"]
    client = get_angelone_client()
    try:
        data = _get_candle_data_with_retry(client, {
            "exchange": "NSE",
            "symboltoken": str(symbol_token),
            "interval": "FIFTEEN_MINUTE",
            "fromdate": f"{trade_date.isoformat()} 09:15",
            "todate": now.astimezone(IST).strftime("%Y-%m-%d %H:%M"),
        }, symbol, "FIFTEEN_MINUTE")
    except Exception:
        if cached:
            return cached["data"]
        raise
    with _historical_cache_lock:
        _fifteen_minute_cache[cache_key] = {"at": time.monotonic(), "data": data}
    return data


def get_angelone_websocket_credentials():
    from constant import get_angelone_credentials
    get_angelone_client()
    data = _session_data or {}
    jwt_token = data.get("jwtToken")
    feed_token = data.get("feedToken")
    credentials = get_angelone_credentials(required=True)
    if not jwt_token or not feed_token:
        raise RuntimeError("Angel One login did not return both JWT and feed token required for WebSocket.")
    return {"jwt_token": str(jwt_token).removeprefix("Bearer "), "feed_token": str(feed_token), "api_key": credentials["api_key"], "client_code": credentials["client_code"]}


def get_historical_candles(symbol, symbol_token, interval, from_date, to_date):
    client = get_angelone_client()
    return _get_candle_data_with_retry(client, {
        "exchange": "NSE",
        "symboltoken": str(symbol_token),
        "interval": str(interval),
        "fromdate": str(from_date),
        "todate": str(to_date),
    }, symbol, str(interval))


def get_5m_candles(symbol, symbol_token, now=None):
    now = now or datetime.now(IST)
    local_now = now.astimezone(IST)
    day = local_now.date()
    bucket_minute = (local_now.minute // 5) * 5
    bucket = local_now.replace(minute=bucket_minute, second=0, microsecond=0).isoformat()
    cache_key = (str(symbol).upper(), str(symbol_token), day.isoformat(), bucket)
    now_ts = time.monotonic()
    with _historical_cache_lock:
        cached = _five_minute_cache.get(cache_key)
        if cached and now_ts - cached["at"] < 300:
            return cached["data"]
    try:
        rows = get_historical_candles(
            symbol, symbol_token, "FIVE_MINUTE",
            f"{day.isoformat()} 09:15",
            local_now.strftime("%Y-%m-%d %H:%M")
        )
    except Exception:
        if cached:
            return cached["data"]
        raise
    with _historical_cache_lock:
        _five_minute_cache[cache_key] = {"at": now_ts, "data": rows}
        if len(_five_minute_cache) > 3000:
            for old_key in list(_five_minute_cache)[:1000]:
                _five_minute_cache.pop(old_key, None)
    return rows


def get_1h_candles(symbol, symbol_token, now=None, lookback_days=14):
    now = now or datetime.now(IST)
    local_now = now.astimezone(IST)
    day = local_now.date()
    minutes_from_open = local_now.hour * 60 + local_now.minute - (9 * 60 + 15)
    completed_bucket = max(minutes_from_open, 0) // 60
    cache_key = (str(symbol).upper(), str(symbol_token), day.isoformat(), int(lookback_days), completed_bucket)
    now_ts = time.monotonic()
    with _historical_cache_lock:
        cached = _one_hour_cache.get(cache_key)
        if cached and now_ts - cached["at"] < 300:
            return cached["data"]
    start = day - timedelta(days=int(lookback_days))
    try:
        rows = get_historical_candles(
            symbol, symbol_token, "ONE_HOUR",
            f"{start.isoformat()} 09:15",
            local_now.strftime("%Y-%m-%d %H:%M")
        )
    except Exception:
        if cached:
            return cached["data"]
        raise
    with _historical_cache_lock:
        _one_hour_cache[cache_key] = {"at": time.monotonic(), "data": rows}
        if len(_one_hour_cache) > 3000:
            for old_key in list(_one_hour_cache)[:1000]:
                _one_hour_cache.pop(old_key, None)
    return rows


def get_daily_candles(symbol, symbol_token, now=None, lookback_days=45):
    from datetime import timedelta
    now = now or datetime.now(IST)
    end = now.astimezone(IST)
    start = end.date() - timedelta(days=int(lookback_days))
    return get_historical_candles(
        symbol, symbol_token, "ONE_DAY",
        f"{start.isoformat()} 09:15",
        end.strftime("%Y-%m-%d %H:%M")
    )
