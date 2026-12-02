import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import (
    get_intraday_15m_gain_scan_logs,
    get_storage_report,
    init_db,
    run_storage_maintenance,
)
from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="Intraday Gain Agent Logs", page_icon="📋", layout="wide")
init_db()

st.title("📋 Intraday Gain Agent Logs")
st.caption("Per-run audit of the latest fully completed 15m or 1h candle selected in Global Settings.")

left, right = st.columns([1, 4])
with left:
    if st.button("↻ Refresh logs", width="stretch"):
        st.rerun()
with right:
    settings = get_global_settings()
    st.info(
        f"Agent: {'ON' if settings.get('intraday_15m_gain_agent_enabled', True) else 'OFF'} · "
        f"Timeframe: {settings.get('intraday_gain_agent_timeframe', '15m')} · "
        f"Gain range: {settings['intraday_15m_gain_agent_min_pct']:.2f}%–{settings['intraday_15m_gain_agent_max_pct']:.2f}% · "
        f"Method: {settings['gain_mode']} · Source: Yahoo Finance"
    )

logs = get_intraday_15m_gain_scan_logs(limit=1000)
if not logs:
    st.warning("No scan logs yet. Logs will appear after the agent completes its next scheduled scan.")
    selected_log = None
else:
    dates = sorted({str(row["trade_date"]) for row in logs}, reverse=True)
    selected_date = st.selectbox("Trading date", dates, index=0)
    day_logs = [row for row in logs if str(row["trade_date"]) == selected_date]
    options = list(range(len(day_logs)))
    labels = [
        f"{row['started_at']} · {row['status'].upper()} · "
        f"{row['candles_checked']}/{row['universe_count']} checked · "
        f"{row['matches_count']} matches · {row['alerts_sent']} alerts"
        for row in day_logs
    ]
    selected_index = st.selectbox("Select scan run", options, format_func=lambda i: labels[i])
    selected_log = day_logs[selected_index]

if selected_log:
    st.markdown("### Scan summary")
    a, b, c, d, e, f = st.columns(6)
    a.metric("Universe", selected_log["universe_count"])
    b.metric("Yahoo symbols", selected_log["downloaded_symbols"])
    c.metric("Candles checked", selected_log["candles_checked"])
    d.metric("Gain matches", selected_log["matches_count"])
    e.metric("Telegram sent", selected_log["alerts_sent"])
    f.metric("Errors", selected_log["errors_count"])
    st.caption(
        f"Started: {selected_log['started_at']} · Finished: {selected_log['finished_at']} · "
        f"Status: {selected_log['status']} · {selected_log['message'] or ''}"
    )

    stocks = selected_log.get("matches", [])
    frame = pd.DataFrame(stocks)
    if not frame.empty:
        st.markdown("### Stock-by-stock scan results")
        search_col, status_col = st.columns([2, 1])
        with search_col:
            query = st.text_input("Search symbol", placeholder="e.g. RELIANCE")
        with status_col:
            statuses = ["All"] + sorted(frame["status"].fillna("unknown").astype(str).unique().tolist())
            chosen_status = st.selectbox("Result status", statuses)
        view = frame.copy()
        if query.strip():
            view = view[view["symbol"].astype(str).str.contains(query.strip(), case=False, na=False)]
        if chosen_status != "All":
            view = view[view["status"].astype(str) == chosen_status]
        columns = [
            "symbol", "company", "timeframe", "candle_start", "candle_end",
            "open", "high", "low", "close", "gain_pct",
            "minimum_gain_pct", "maximum_gain_pct", "status", "detail",
        ]
        display = view[[col for col in columns if col in view.columns]].rename(columns={
            "symbol": "Stock", "company": "Company", "timeframe": "Timeframe",
            "candle_start": "Candle start", "candle_end": "Candle close",
            "open": "Open", "high": "High", "low": "Low", "close": "Close",
            "gain_pct": "Gain %", "minimum_gain_pct": "Min %", "maximum_gain_pct": "Max %",
            "status": "Result", "detail": "Details",
        })
        st.dataframe(display, width="stretch", hide_index=True)
        st.download_button(
            "Download this scan as CSV",
            data=display.to_csv(index=False).encode("utf-8"),
            file_name=f"intraday_gain_agent_scan_{selected_log['trade_date']}_{selected_log['id']}.csv",
            mime="text/csv",
        )
    else:
        st.warning("This run did not store any per-stock scan rows.")

    errors = selected_log.get("errors", [])
    if errors:
        with st.expander(f"Scan errors ({len(errors)})", expanded=True):
            for error in errors:
                st.error(error)

st.divider()
st.markdown("### App storage usage")
try:
    storage = get_storage_report()
    sizes = storage["file_sizes"]
    total_mb = storage["total_bytes"] / (1024 * 1024)
    db_mb = sizes["database"] / (1024 * 1024)
    wal_mb = sizes["wal"] / (1024 * 1024)
    shm_mb = sizes["shared_memory"] / (1024 * 1024)
    x, y, z, q = st.columns(4)
    x.metric("Total SQLite files", f"{total_mb:.2f} MB")
    y.metric("Main database", f"{db_mb:.2f} MB")
    z.metric("WAL file", f"{wal_mb:.2f} MB")
    q.metric("Reclaimable pages", f"{storage['reclaimable_bytes'] / (1024 * 1024):.2f} MB")
    with st.expander("Database table sizes (row counts)"):
        table_frame = pd.DataFrame(
            [{"Table": name, "Rows": count} for name, count in storage["table_rows"].items()]
        ).sort_values("Rows", ascending=False)
        st.dataframe(table_frame, width="stretch", hide_index=True)
    st.caption("Storage path: " + storage["database_path"])
    st.warning(
        "Cleanup retains all historical 5m/15m/1h candles, backtest data, AI reviews, and sent trading alerts. "
        "It only trims temporary order-book snapshots, old operational scan logs, and stale agent setup state."
    )
    if st.button("Run safe cleanup + compact database", type="primary"):
        with st.spinner("Cleaning temporary records and compacting SQLite..."):
            result = run_storage_maintenance(vacuum=True)
        st.success(
            "Cleanup completed · "
            f"removed {result['orderbook_snapshots_removed']:,} old order-book snapshots, "
            f"{result['orderbook_alerts_removed']:,} old order-book alerts, "
            f"{result['scan_runs_removed']:,} old global scan logs, and "
            f"{result['agent_scan_logs_removed']:,} old gain-agent scan logs."
        )
        st.rerun()
except Exception as exc:
    st.error(f"Could not read database storage usage: {exc}")
