import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import get_ai_reversal_reviews, get_agent_alerts, init_db

st.set_page_config(page_title="AI Alert Review", page_icon="🧠", layout="wide")
init_db()

st.title("🧠 AI Alert Review")
st.caption("Live independent reversal-AI audit trail · provider, model, stock decisions, validation and Telegram delivery")

refresh_col, info_col = st.columns([1, 3])
with refresh_col:
    if st.button("↻ Refresh reviews", use_container_width=True):
        st.rerun()
with info_col:
    st.info("A review row is saved only after an eligible stock reaches the AI review stage. Historical rows from before this feature was deployed cannot be reconstructed.")

rows = get_ai_reversal_reviews(limit=5000)
if not rows:
    st.warning("No new AI review records have been saved yet. New per-stock reviews will appear after the live AI monitor runs following deployment.")
    frame = pd.DataFrame(columns=[
        "trade_date", "review_time", "symbol", "provider", "model", "status",
        "decision", "confidence", "candle_time", "telegram_status",
        "validation_reason", "telegram_error", "rationale", "payload"
    ])
else:
    frame = pd.DataFrame(rows)
dates = sorted(frame["trade_date"].dropna().astype(str).unique().tolist(), reverse=True)
if not dates:
    dates = [datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()]
selected_date = st.selectbox("Trading date", dates, index=0)
view = frame.loc[frame["trade_date"].astype(str) == selected_date].copy()

providers = ["All"] + sorted([str(x) for x in view["provider"].dropna().unique() if str(x).strip()])
selected_provider = st.selectbox("AI provider", providers, index=0)
if selected_provider != "All":
    view = view.loc[view["provider"].astype(str) == selected_provider]

statuses = ["All"] + sorted([str(x) for x in view["status"].dropna().unique() if str(x).strip()])
selected_status = st.selectbox("Review status", statuses, index=0)
if selected_status != "All":
    view = view.loc[view["status"].astype(str) == selected_status]

reviewed_count = len(view)
buy_count = int((view["decision"].astype(str).str.upper() == "BUY").sum())
watch_count = int((view["decision"].astype(str).str.upper() == "WATCH").sum())
no_trade_count = int((view["decision"].astype(str).str.upper().isin(["NO_TRADE", "NO TRADE"])).sum())
sent_count = int((view["telegram_status"].astype(str).str.upper() == "SENT").sum())
failed_count = int((view["status"].astype(str).str.upper().isin(["AI_ERROR", "DATA_ERROR", "BUY_ALERT_FAILED"])).sum())
waiting_count = int((view["status"].astype(str).str.upper().isin(["WAITING_FOR_DATA", "SKIPPED_GAIN", "NO_WATCHLIST"])).sum())

m1, m2, m3, m4, m5, m6, m7 = st.columns(7)
m1.metric("Review records", reviewed_count)
m2.metric("AI BUY decisions", buy_count)
m3.metric("WATCH", watch_count)
m4.metric("NO_TRADE", no_trade_count)
m5.metric("Telegram sent", sent_count)
m6.metric("Errors", failed_count)
m7.metric("Waiting / skipped", waiting_count)

st.markdown("### Review history")
columns = [
    "review_time", "symbol", "provider", "model", "status", "decision",
    "confidence", "candle_time", "telegram_status", "validation_reason", "telegram_error"
]
display = view[[col for col in columns if col in view.columns]].copy()
display = display.rename(columns={
    "review_time": "Review time (IST)",
    "symbol": "Stock",
    "provider": "Provider",
    "model": "Model",
    "status": "Review status",
    "decision": "AI decision",
    "confidence": "Confidence",
    "candle_time": "5M candle reviewed",
    "telegram_status": "Telegram",
    "validation_reason": "Validation / error reason",
    "telegram_error": "Telegram error",
})
if display.empty:
    st.info("No records match the selected filters.")
else:
    st.dataframe(display, use_container_width=True, hide_index=True)

st.markdown("### Individual AI review")
symbols = sorted(view["symbol"].astype(str).unique().tolist())
if symbols:
    selected_symbol = st.selectbox("Stock details", symbols)
    stock_rows = view.loc[view["symbol"].astype(str) == selected_symbol].sort_values("review_time", ascending=False)
    for _, row in stock_rows.iterrows():
        stamp = str(row.get("review_time", ""))
        heading = f"{stamp} · {row.get('provider', '')} · {row.get('decision', '') or row.get('status', '')}"
        with st.expander(heading, expanded=False):
            st.write(f"**Model:** {row.get('model') or 'Unknown'}")
            st.write(f"**Status:** {row.get('status') or 'Unknown'}")
            st.write(f"**Decision:** {row.get('decision') or 'No decision returned'}")
            st.write(f"**Confidence:** {row.get('confidence') if row.get('confidence') is not None else 'Not provided'}")
            st.write(f"**5M candle:** {row.get('candle_time') or 'Not available'}")
            st.write(f"**Validation:** {row.get('validation_reason') or 'No validation rejection'}")
            st.write(f"**Telegram:** {row.get('telegram_status') or 'Not attempted'}")
            if row.get("telegram_error"):
                st.error(str(row.get("telegram_error")))
            if row.get("rationale"):
                st.markdown("**AI rationale**")
                st.write(row.get("rationale"))
            payload = row.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except (TypeError, ValueError):
                    payload = {"raw_payload": payload}
            if isinstance(payload, dict):
                data_sources = payload.get("_data_sources")
                review_settings = payload.get("_review_settings")
                if data_sources:
                    st.markdown("**Market data sources**")
                    st.json(data_sources)
                if review_settings:
                    st.markdown("**Global settings at review time**")
                    st.json(review_settings)
                analysis_payload = {
                    key: value for key, value in payload.items()
                    if key not in {"_data_sources", "_review_settings"}
                }
                if analysis_payload:
                    st.markdown("**AI response / analysis payload**")
                    st.json(analysis_payload)
            elif payload:
                st.write(payload)

st.markdown("### Existing AI BUY alert delivery records")
delivery_rows = [
    item for item in get_agent_alerts(limit=1000)
    if str(item.get("alert_type", "")).upper() == "AI_PULLBACK_BUY"
    and str(item.get("created_at", "")).startswith(selected_date)
]
if delivery_rows:
    delivery_frame = pd.DataFrame([{
        "Created (IST)": item.get("created_at"),
        "Stock": item.get("symbol"),
        "Alert status": item.get("status"),
        "Error": item.get("error"),
        "5M candle": item.get("candle_time"),
        "Payload": item.get("payload", {}),
    } for item in delivery_rows])
    st.dataframe(delivery_frame, use_container_width=True, hide_index=True)
else:
    st.caption("No existing AI BUY delivery attempts are recorded for this date. This table only reflects previously claimed BUY alerts, not WATCH / NO_TRADE reviews.")

st.caption("Statuses distinguish AI review, BUY validation rejection, Telegram delivery failure, AI omission and AI request errors. A BUY decision is not a sent alert unless Telegram status is SENT.")
