import logging
import threading
import time
from datetime import datetime, time as clock_time
from zoneinfo import ZoneInfo

from SmartApi.smartWebSocketV2 import SmartWebSocketV2

from angelone_provider import get_angelone_websocket_credentials, get_nse_eq_token_map
from database import get_orderbook_watchlist, save_orderbook_snapshot, claim_orderbook_alert, finish_orderbook_alert
from telegram_alerts import send_orderbook_alert

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
_lock = threading.RLock()
_manager = None


def _price(value):
    try:
        number = float(value or 0)
        return number / 100.0 if number > 100000 else number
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
        self.started = False
        self._lock = threading.RLock()

    def _on_open(self, wsapp):
        self.connected = True
        self.last_error = ""
        try:
            symbols = get_orderbook_watchlist()
            token_map = get_nse_eq_token_map([r["symbol"] for r in symbols])
            self.token_symbols = {str(token): r["symbol"] for r in symbols
                                  for token in [token_map.get(r["symbol"])] if token}
            tokens = list(self.token_symbols)
            if not tokens:
                self.last_error = "No selected stocks have NSE EQ instrument tokens."
                return
            if len(tokens) > 50:
                self.last_error = "DEPTH mode supports at most 50 selected NSE cash tokens per subscription. Reduce the selected list."
                tokens = tokens[:50]
                self.token_symbols = {t: self.token_symbols[t] for t in tokens}
            token_list = [{"exchangeType": 1, "tokens": tokens}]
            self.ws.subscribe("new15depth01", 4, token_list)
            self.ws.subscribe("new15ltp001", 1, token_list)
            logger.info("Order-book WebSocket subscribed to %s NSE stocks", len(tokens))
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
        with self._lock:
            row = self.latest.setdefault(symbol, {"symbol": symbol})
            row["updated_at"] = now.isoformat(timespec="seconds")
            self.last_message_at = now
            mode = data.get("subscription_mode")
            if mode == 1 or "last_traded_price" in data:
                row["ltp"] = _price(data.get("last_traded_price"))
            if mode == 4 or "depth_20_buy_data" in data:
                row["bids"] = [
                    {"price": _price(x.get("price")), "quantity": int(x.get("quantity") or 0),
                     "orders": int(x.get("num_of_orders") or 0)}
                    for x in data.get("depth_20_buy_data", []) if _price(x.get("price")) > 0
                ]
                row["asks"] = [
                    {"price": _price(x.get("price")), "quantity": int(x.get("quantity") or 0),
                     "orders": int(x.get("num_of_orders") or 0)}
                    for x in data.get("depth_20_sell_data", []) if _price(x.get("price")) > 0
                ]
                row["depth_updated_at"] = now.isoformat(timespec="seconds")

    def _on_error(self, wsapp, error):
        self.last_error = str(error)
        self.connected = False
        logger.warning("Order-book WebSocket error: %s", error)

    def _on_close(self, wsapp, *args):
        self.connected = False
        logger.warning("Order-book WebSocket closed: %s", args)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        credentials = get_angelone_websocket_credentials()
        self.ws = SmartWebSocketV2(
            auth_token=credentials["jwt_token"],
            api_key=credentials["api_key"],
            client_code=credentials["client_code"],
            feed_token=credentials["feed_token"],
            max_retry_attempt=10,
            retry_strategy=1,
            retry_delay=5,
            retry_multiplier=2,
            retry_duration=60,
        )
        self.ws.on_open = self._on_open
        self.ws.on_data = self._on_data
        self.ws.on_error = self._on_error
        self.ws.on_close = self._on_close
        self.thread = threading.Thread(target=self._run, name="new15-orderbook-ws", daemon=True)
        self.thread.start()
        self.started = True

    def _run(self):
        while True:
            now = datetime.now(IST)
            if now.weekday() >= 5 or not (clock_time(9, 20) <= now.time() <= clock_time(15, 31)):
                time.sleep(10)
                continue
            try:
                if self.ws:
                    self.ws.connect()
            except Exception as exc:
                self.last_error = str(exc)
                self.connected = False
                logger.exception("Order-book WebSocket connection failed")
            time.sleep(5)

    def snapshot(self):
        with self._lock:
            return [dict(value) for value in self.latest.values()]


def start_orderbook_websocket():
    global _manager
    with _lock:
        if _manager is None:
            _manager = OrderBookMonitor()
        _manager.start()
        return _manager


def get_orderbook_status():
    with _lock:
        if _manager is None:
            return {"connected": False, "last_error": "", "last_message_at": None, "rows": []}
        return {"connected": _manager.connected, "last_error": _manager.last_error,
                "last_message_at": _manager.last_message_at, "rows": _manager.snapshot()}


def evaluate_orderbook_alerts():
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (clock_time(9, 20) <= now.time() <= clock_time(15, 30)):
        return {"checked": 0, "alerts": 0}
    manager = start_orderbook_websocket()
    rows = manager.snapshot()
    checked = alerts = 0
    for row in rows:
        ltp = float(row.get("ltp") or 0)
        bids = row.get("bids") or []
        depth_time = row.get("depth_updated_at")
        if ltp <= 0 or not bids or not depth_time:
            continue
        try:
            age = (now - datetime.fromisoformat(depth_time)).total_seconds()
        except ValueError:
            continue
        if age > 15:
            continue
        below = [b for b in bids if 0 < ltp - b["price"] <= 0.30]
        above = [b for b in bids if b["price"] >= ltp]
        below_qty = sum(b["quantity"] for b in below)
        below_orders = sum(b["orders"] for b in below)
        above_qty = sum(b["quantity"] for b in above)
        checked += 1
        save_orderbook_snapshot(row, ltp, below_qty, below_orders, above_qty)
        # Conservative default: at least 5,000 displayed shares within 30 paise,
        # across at least 2 price levels. These are visible aggregate levels, not executions.
        if below_qty < 5000 or len(below) < 2:
            continue
        alert = {
            "symbol": row["symbol"], "ltp": ltp, "below_qty": below_qty,
            "below_orders": below_orders, "below_levels": below,
            "above_qty": above_qty, "above_levels": above,
            "observed_at": now.isoformat(timespec="seconds"),
        }
        if not claim_orderbook_alert(alert):
            continue
        try:
            send_orderbook_alert(alert)
            finish_orderbook_alert(row["symbol"], "sent", "")
            alerts += 1
        except Exception as exc:
            finish_orderbook_alert(row["symbol"], "failed", str(exc))
            logger.exception("Order-book Telegram alert failed for %s", row["symbol"])
    return {"checked": checked, "alerts": alerts}
