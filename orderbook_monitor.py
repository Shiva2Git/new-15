import importlib.util
import logging
import threading
import time
from datetime import datetime, time as clock_time
from zoneinfo import ZoneInfo

from SmartApi.smartWebSocketV2 import SmartWebSocketV2
_provider_path = __file__.replace("orderbook_monitor.py", "angelone_provider.py")
_provider_spec = importlib.util.spec_from_file_location("new15_local_angelone_provider", _provider_path)
_provider_module = importlib.util.module_from_spec(_provider_spec)
_provider_spec.loader.exec_module(_provider_module)
get_angelone_websocket_credentials = _provider_module.get_angelone_websocket_credentials
get_nse_eq_token_map = _provider_module.get_nse_eq_token_map
_db_spec = importlib.util.spec_from_file_location("new15_local_database", __file__.replace("orderbook_monitor.py", "database.py"))
_db_module = importlib.util.module_from_spec(_db_spec)
_db_spec.loader.exec_module(_db_module)
get_watchlist = _db_module.get_watchlist
save_orderbook_snapshot = _db_module.save_orderbook_snapshot
claim_orderbook_alert = _db_module.claim_orderbook_alert
finish_orderbook_alert = _db_module.finish_orderbook_alert
from telegram_alerts import send_orderbook_alert

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
_manager_lock = threading.RLock()
_manager = None

def _price_from_paise(value):
    try:
        return float(value or 0) / 100.0
    except (TypeError, ValueError):
        return 0.0

class OrderBookMonitor:
    def __init__(self):
        self.ws = None
        self.thread = None
        self.connected = False
        self.last_error = ""
        self.last_message_at = None
        self.latest = {}
        self.token_symbols = {}
        self.subscribed_tokens = set()
        self.session_date = None
        self._lock = threading.RLock()

    def subscribe_watchlist(self):
        if not self.connected or not self.ws:
            return
        stocks = get_watchlist(datetime.now(IST).date().isoformat())
        token_map = get_nse_eq_token_map([r["symbol"] for r in stocks])
        token_symbols = {str(token_map[r["symbol"]]): r["symbol"] for r in stocks if r["symbol"] in token_map}
        new_tokens = [token for token in token_symbols if token not in self.subscribed_tokens]
        self.token_symbols.update(token_symbols)
        if not new_tokens:
            return
        for offset in range(0, len(new_tokens), 50):
            token_batch = new_tokens[offset:offset + 50]
            token_list = [{"exchangeType": 1, "tokens": token_batch}]
            self.ws.subscribe("new15depth01", 4, token_list)
            self.ws.subscribe("new15ltp001", 1, token_list)
            self.subscribed_tokens.update(token_batch)
        logger.info("Subscribed to Angel One DEPTH + LTP for %s selected NSE stocks", len(new_tokens))

    def _on_open(self, wsapp):
        self.connected = True
        self.last_error = ""
        try:
            self.subscribe_watchlist()
        except Exception as exc:
            self.last_error = str(exc)
            logger.exception("Order-book subscription failed")

    def _on_data(self, wsapp, data):
        if not isinstance(data, dict):
            return
        token = str(data.get("token") or data.get("symbolToken") or "")
        symbol = self.token_symbols.get(token)
        if not symbol:
            return
        now = datetime.now(IST)
        mode = data.get("subscription_mode")
        with self._lock:
            row = self.latest.setdefault(symbol, {"symbol": symbol})
            row["updated_at"] = now.isoformat(timespec="seconds")
            self.last_message_at = now
            if mode == 1:
                row["ltp"] = _price_from_paise(data.get("last_traded_price"))
                row["ltp_updated_at"] = now.isoformat(timespec="seconds")
            elif mode == 4:
                row["bids"] = [{"price": _price_from_paise(x.get("price")),
                                "quantity": int(x.get("quantity") or 0),
                                "orders": int(x.get("num_of_orders") or 0)}
                               for x in data.get("depth_20_buy_data", [])
                               if _price_from_paise(x.get("price")) > 0 and int(x.get("quantity") or 0) > 0]
                row["asks"] = [{"price": _price_from_paise(x.get("price")),
                                "quantity": int(x.get("quantity") or 0),
                                "orders": int(x.get("num_of_orders") or 0)}
                               for x in data.get("depth_20_sell_data", [])
                               if _price_from_paise(x.get("price")) > 0 and int(x.get("quantity") or 0) > 0]
                row["depth_updated_at"] = now.isoformat(timespec="seconds")

    def _on_error(self, *args):
        self.last_error = " ".join(str(x) for x in args)
        self.connected = False
        logger.warning("Angel One order-book WebSocket error: %s", self.last_error)

    def _on_close(self, *args):
        self.connected = False
        logger.warning("Angel One order-book WebSocket closed: %s", args)

    def start(self):
        if self.thread and self.thread.is_alive():
            if self.connected:
                self.subscribe_watchlist()
            return
        self._configure_websocket()
        self.thread = threading.Thread(target=self._run, name="new15-orderbook-ws", daemon=True)
        self.thread.start()

    def _configure_websocket(self):
        credentials = get_angelone_websocket_credentials()
        self.ws = SmartWebSocketV2(
            auth_token=credentials["jwt_token"], api_key=credentials["api_key"],
            client_code=credentials["client_code"], feed_token=credentials["feed_token"],
            max_retry_attempt=5, retry_strategy=1, retry_delay=3,
            retry_multiplier=2, retry_duration=5,
        )
        self.ws.on_open = self._on_open
        self.ws.on_data = self._on_data
        self.ws.on_error = self._on_error
        self.ws.on_close = self._on_close
        self.session_date = datetime.now(IST).date()

    def _run(self):
        while True:
            now = datetime.now(IST)
            if now.weekday() >= 5 or not (clock_time(9, 30) <= now.time() <= clock_time(15, 31)):
                time.sleep(10)
                continue
            try:
                if self.session_date != now.date():
                    self._configure_websocket()
                self.ws.connect()
            except Exception as exc:
                self.last_error = str(exc)
                self.connected = False
                logger.exception("Order-book WebSocket connection failed")
            time.sleep(5)

    def stop(self):
        self.connected = False
        self.subscribed_tokens.clear()
        try:
            if self.ws:
                self.ws.close_connection()
        except Exception as exc:
            self.last_error = str(exc)

    def snapshot(self):
        with self._lock:
            return [dict(value) for value in self.latest.values()]

def start_orderbook_websocket():
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = OrderBookMonitor()
        _manager.start()
        return _manager

def get_orderbook_status():
    with _manager_lock:
        if _manager is None:
            return {"connected": False, "last_error": "", "last_message_at": None, "rows": []}
        return {"connected": _manager.connected, "last_error": _manager.last_error,
                "last_message_at": _manager.last_message_at, "rows": _manager.snapshot()}

def evaluate_orderbook_alerts():
    now = datetime.now(IST)
    if now.weekday() >= 5 or now.time() > clock_time(15, 30):
        with _manager_lock:
            if _manager is not None:
                _manager.stop()
        return {"checked": 0, "alerts": 0}
    if now.time() < clock_time(9, 30):
        return {"checked": 0, "alerts": 0}
    manager = start_orderbook_websocket()
    checked = alerts = 0
    for row in manager.snapshot():
        ltp = float(row.get("ltp") or 0)
        bids = row.get("bids") or []
        depth_time = row.get("depth_updated_at")
        ltp_time = row.get("ltp_updated_at")
        if ltp <= 0 or not bids or not depth_time or not ltp_time:
            continue
        try:
            depth_age = (now - datetime.fromisoformat(depth_time)).total_seconds()
            ltp_age = (now - datetime.fromisoformat(ltp_time)).total_seconds()
        except ValueError:
            continue
        if depth_age > 15 or ltp_age > 10:
            continue
        below = [b for b in bids if 0 < ltp - b["price"] <= 0.30]
        above = [b for b in bids if b["price"] > ltp]
        below_qty = sum(b["quantity"] for b in below)
        below_orders = sum(b["orders"] for b in below)
        above_qty = sum(b["quantity"] for b in above)
        checked += 1
        save_orderbook_snapshot(row, ltp, below_qty, below_orders, above_qty)
        near_support_signal = below_qty >= 5000 and len(below) >= 2
        above_ltp_signal = above_qty >= 1000 and len(above) >= 1
        if not near_support_signal and not above_ltp_signal:
            continue
        signal_types = []
        if near_support_signal:
            signal_types.append("NEAR_PRICE_BID_CLUSTER")
        if above_ltp_signal:
            signal_types.append("BID_ABOVE_LTP")
        alert = {"symbol": row["symbol"], "ltp": ltp, "below_qty": below_qty,
                 "below_orders": below_orders, "below_levels": below,
                 "above_qty": above_qty, "above_levels": above,
                 "signal_type": " + ".join(signal_types),
                 "observed_at": now.isoformat(timespec="seconds")}
        if not claim_orderbook_alert(alert, cooldown_seconds=300):
            continue
        try:
            send_orderbook_alert(alert)
            finish_orderbook_alert(row["symbol"], "sent", "")
            alerts += 1
        except Exception as exc:
            finish_orderbook_alert(row["symbol"], "failed", str(exc))
            logger.exception("Order-book Telegram alert failed for %s", row["symbol"])
    return {"checked": checked, "alerts": alerts}