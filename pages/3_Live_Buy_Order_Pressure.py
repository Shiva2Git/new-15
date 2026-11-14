import streamlit as st
import pandas as pd
from datetime import datetime, time
from zoneinfo import ZoneInfo

from constant import angelone_configured, telegram_configured
from database import get_orderbook_watchlist, set_orderbook_watchlist, get_orderbook_alerts
from scanner import load_nifty500
from orderbook_monitor import start_orderbook_websocket, get_orderbook_status

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="Live Buy-Order Pressure", page_icon="📡", layout="wide")
st.title("📡 Live Buy-Order Pressure")
st.caption("Angel One NSE DEPTH WebSocket · dynamic LTP-relative bid levels · alert-only")

now = datetime.now(IST)
available = load_nifty500()
symbols = [r["symbol"] for r in available]
companies = {r["symbol"]: r.get("company", "") for r in available}
saved = get_orderbook_watchlist()
saved_symbols = [r["symbol"] for r in saved if r["symbol"] in symbols]

st.info("Select NSE EQ stocks from the Nifty 500 universe. You can save your watchlist before 9:20 AM. DEPTH mode provides aggregated visible bid/ask levels, not individual investor orders.")
if not angelone_configured():
    st.error("Angel One credentials are not configured.")
if not telegram_configured():
    st.warning("Telegram credentials are not configured. Live dashboard data can still be inspected, but alerts cannot be delivered.")

with st.form("orderbook_watchlist_form"):
    selected = st.multiselect("Stocks to monitor", symbols, default=saved_symbols,
                              format_func=lambda s: f"{s} — {companies.get(s, '')}")
    save = st.form_submit_button("Save selected stocks", type="primary")
if save:
    if len(selected) > 50:
        st.error("Angel One DEPTH mode supports up to 50 NSE cash stocks per subscription. Select 50 or fewer.")
    else:
        set_orderbook_watchlist(selected, companies)
        st.success(f"Saved {len(selected)} stocks for live monitoring.")
        st.rerun()

if now.weekday() >= 5 or now.time() < time(9, 20) or now.time() > time(15, 30):
    st.caption("Monitoring window: NSE weekdays, 9:20 AM–3:30 PM IST.")
elif saved_symbols and angelone_configured():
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
        st.info("Waiting for live Angel One DEPTH and LTP packets. Keep this page open during market hours.")
    alerts = get_orderbook_alerts(limit=30)
    if alerts:
        st.markdown("#### Recent buy-pressure alerts")
        st.dataframe(pd.DataFrame([dict(x) for x in alerts]), use_container_width=True, hide_index=True)

live_panel()
