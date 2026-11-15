import streamlit as st
import pandas as pd
from datetime import datetime, time
from zoneinfo import ZoneInfo

from constant import angelone_configured, telegram_configured
import importlib.util
from pathlib import Path

_db_path = Path(__file__).resolve().parents[1] / "database.py"
_db_spec = importlib.util.spec_from_file_location("new15_local_database", _db_path)
_db_module = importlib.util.module_from_spec(_db_spec)
_db_spec.loader.exec_module(_db_module)
get_watchlist = _db_module.get_watchlist
get_orderbook_alerts = _db_module.get_orderbook_alerts
from orderbook_monitor import start_orderbook_websocket, get_orderbook_status

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="Live Buy-Order Pressure", page_icon="📡", layout="wide")
st.title("📡 Live Buy-Order Pressure")
st.caption("Angel One NSE DEPTH WebSocket · dynamic LTP-relative bid levels · alert-only")

now = datetime.now(IST)
today = now.date()
selected_rows = get_watchlist(today.isoformat())
selected_symbols = [row["symbol"] for row in selected_rows]

st.info("This page automatically reuses today's existing 9:15–9:30 opening-momentum scan: 15-minute gain ≥3.5%, EQ series, price ₹50–₹3,000. No separate stock selection is needed.")
st.metric("Today's qualifying stocks", len(selected_symbols))
if selected_rows:
    selected_frame = pd.DataFrame([dict(row) for row in selected_rows])
    st.dataframe(selected_frame[["symbol", "company", "gain_pct", "close", "volume"]], use_container_width=True, hide_index=True)
else:
    st.warning("Today's opening scan has not saved qualifying stocks yet. The existing scanner runs at 9:31 AM IST. The live monitor subscribes automatically when those results are saved.")

if not angelone_configured():
    st.error("Angel One credentials are not configured.")
if not telegram_configured():
    st.warning("Telegram credentials are not configured. Live dashboard data can still be inspected, but alerts cannot be delivered.")

if now.weekday() >= 5 or now.time() < time(9, 30) or now.time() > time(15, 30):
    st.caption("Automatic monitoring window: NSE weekdays, 9:30 AM–3:30 PM IST.")
elif selected_symbols and angelone_configured():
    try:
        start_orderbook_websocket()
    except Exception as exc:
        st.error(f"Could not start Angel One depth feed: {exc}")
@st.fragment(run_every=5)
def live_panel():
    status = get_orderbook_status()
    c1, c2, c3 = st.columns(3)
    c1.metric("WebSocket", "Connected" if status["connected"] else "Disconnected")
    c2.metric("Stocks receiving data", len(status["rows"]))
    c3.metric("Last update", status["last_message_at"].strftime("%H:%M:%S") if status["last_message_at"] else "—")
    if status["last_error"]:
        st.warning(status["last_error"])
    rows = status["rows"]
    if rows:
        view = []
        for r in rows:
            ltp = float(r.get("ltp") or 0)
            bids = r.get("bids") or []
            near = [b for b in bids if ltp > 0 and 0 < ltp-b["price"] <= 0.30]
            above = [b for b in bids if ltp > 0 and b["price"] > ltp]
            view.append({
                "Symbol": r["symbol"], "LTP (₹)": ltp,
                "Near bids (₹)": ", ".join(f'{b["price"]:.2f} ({b["quantity"]:,})' for b in near),
                "Near bid qty": sum(b["quantity"] for b in near),
                "Near orders": sum(b["orders"] for b in near),
                "Above LTP bid levels (₹)": ", ".join([f"{b['price']:.2f} ({b['quantity']:,})" for b in above]),
                "Above LTP qty": sum(b["quantity"] for b in above),
                "Depth updated": r.get("depth_updated_at", "—"),
            })
        frame = pd.DataFrame(view).sort_values("Near bid qty", ascending=False)
        st.dataframe(frame, use_container_width=True, hide_index=True)
    else:
        st.info("Waiting for live Angel One DEPTH and LTP packets for today's qualifying momentum stocks. Keep the app process awake during market hours.")
    alerts = get_orderbook_alerts(limit=30)
    if alerts:
        st.markdown("#### Recent buy-pressure alerts")
        st.dataframe(pd.DataFrame([dict(x) for x in alerts]), use_container_width=True, hide_index=True)

live_panel()
