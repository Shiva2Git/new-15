import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pyotp
import requests
from SmartApi import SmartConnect

IST = ZoneInfo("Asia/Kolkata")
MASTER_URL = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
MASTER_CACHE = Path("data/angelone_instruments.json")
REQUEST_GAP_SECONDS = 0.42

_client = None
_client_date = None
_master_map = None
_master_date = None
_client_lock = threading.Lock()
_rate_lock = threading.Lock()
_last_historical_call = 0.0

def _setting(section, key, env_name):
    value = os.getenv(env_name)
    if value:
        return value
    try:
        import streamlit as st
        return st.secrets[section][key]
    except Exception:
        return None

def angelone_configured():
    names = [
        ("angelone", "api_key", "ANGELONE_API_KEY"),
        ("angelone", "client_code", "ANGELONE_CLIENT_CODE"),
        ("angelone", "pin", "ANGELONE_PIN"),
        ("angelone", "totp_secret", "ANGELONE_TOTP_SECRET"),
    ]
    return all(_setting(section, key, env) for section, key, env in names)

def telegram_configured():
    return bool(
        _setting("telegram", "bot_token", "TELEGRAM_BOT_TOKEN")
        and _setting("telegram", "chat_id", "TELEGRAM_CHAT_ID")
    )

def get_angelone_client():
    global _client, _client_date
    today = datetime.now(IST).date()
    with _client_lock:
        if _client is not None and _client_date == today:
            return _client
        api_key = _setting("angelone", "api_key", "ANGELONE_API_KEY")
        client_code = _setting("angelone", "client_code", "ANGELONE_CLIENT_CODE")
        pin = _setting("angelone", "pin", "ANGELONE_PIN")
        totp_secret = _setting("angelone", "totp_secret", "ANGELONE_TOTP_SECRET")
        missing = [
            label for label, value in (
                ("api_key", api_key), ("client_code", client_code),
                ("pin", pin), ("totp_secret", totp_secret)
            ) if not value
        ]
        if missing:
            raise RuntimeError(
                "Angel One credentials are not configured. Missing: "
                + ", ".join(missing)
                + ". Add them under [angelone] in Streamlit secrets."
            )
        client = SmartConnect(api_key=api_key)
        session = client.generateSession(client_code, pin, pyotp.TOTP(totp_secret).now())
        if not session or session.get("status") is not True:
            raise RuntimeError(f"Angel One login failed: {(session or {}).get('message', 'unknown error')}")
        _client = client
        _client_date = today
        return _client

def get_nse_eq_token_map(symbols):
    global _master_map, _master_date
    today = datetime.now(IST).date()
    if _master_map is None or _master_date != today:
        MASTER_CACHE.parent.mkdir(parents=True, exist_ok=True)
        instruments = None
        if MASTER_CACHE.exists():
            modified = datetime.fromtimestamp(MASTER_CACHE.stat().st_mtime, IST).date()
            if modified == today:
                try:
                    instruments = json.loads(MASTER_CACHE.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    instruments = None
        if instruments is None:
            response = requests.get(MASTER_URL, timeout=45, headers={"User-Agent": "Mozilla/5.0"})
            response.raise_for_status()
            raw = response.json()
            instruments = {}
            for item in raw:
                segment = str(item.get("exch_seg", "")).strip().upper()
                symbol = str(item.get("symbol", "")).strip().upper()
                if segment in {"NSE", "NSE_CM", "NSECM"} and symbol.endswith("-EQ"):
                    instruments[symbol[:-3]] = str(item.get("token", "")).strip()
            MASTER_CACHE.write_text(json.dumps(instruments), encoding="utf-8")
        _master_map = instruments
        _master_date = today
    return {symbol: _master_map[symbol] for symbol in symbols if symbol in _master_map}

def _wait_for_historical_slot():
    global _last_historical_call
    with _rate_lock:
        wait = REQUEST_GAP_SECONDS - (time.monotonic() - _last_historical_call)
        if wait > 0:
            time.sleep(wait)
        _last_historical_call = time.monotonic()

def get_15m_candles(symbol, symbol_token, trade_date, now=None):
    client = get_angelone_client()
    now = now or datetime.now(IST)
    _wait_for_historical_slot()
    response = client.getCandleData({
        "exchange": "NSE",
        "symboltoken": str(symbol_token),
        "interval": "FIFTEEN_MINUTE",
        "fromdate": f"{trade_date.isoformat()} 09:15",
        "todate": now.astimezone(IST).strftime("%Y-%m-%d %H:%M"),
    })
    if not response or response.get("status") is not True:
        raise RuntimeError(
            f"Angel One candle request failed for {symbol}: "
            f"{(response or {}).get('message', 'empty response')}"
        )
    return response.get("data") or []
