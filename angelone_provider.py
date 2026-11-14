import json
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pyotp
import requests
from SmartApi import SmartConnect

from constant import get_angelone_credentials, angelone_configured, telegram_configured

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


def get_angelone_client():
    global _client, _client_date
    today = datetime.now(IST).date()
    with _client_lock:
        if _client is not None and _client_date == today:
            return _client
        credentials = get_angelone_credentials(required=True)
        api_key = credentials["api_key"]
        client_code = credentials["client_code"]
        pin = credentials["pin"]
        totp_secret = credentials["totp_secret"]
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
