import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import get_pattern_scheduler_runs
from global_settings import get_global_settings
from scanner import TIMEFRAME_CONFIG, scan_nifty_patterns
from scheduler import start_scheduler
from telegram_alerts import send_pattern_alert, send_pattern_breakout_buy_alert

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="NSE Bullish Pattern Scanner", page_icon="📈", layout="wide")

try:
    scheduler_running = start_scheduler().running
except Exception:
    scheduler_running = False
    logging.exception("Could not start automatic pattern scheduler")

settings = get_global_settings()
automatic_runs = get_pattern_scheduler_runs(limit=10)
timeframe = settings["timeframe"]
config = TIMEFRAME_CONFIG[timeframe]
timeframe_label = config["label"]
now = datetime.now(IST)

st.markdown(f"""
<style>
.stApp{{background:#0b1120}}
[data-testid="stSidebar"]{{background:#111a2e}}
.hero{{padding:22px 26px;border:1px solid #263653;border-radius:16px;background:linear-gradient(120deg,#14243d,#101827);margin-bottom:16px}}
.hero h1{{margin:0;color:#f4f7fb;font-size:28px}}
.hero p{{color:#9fb0c8;margin:8px 0 0}}
[data-testid="stMetric"]{{background:#111c30;border:1px solid #263653;padding:14px;border-radius:12px}}
</style>
<div class="hero">
<h1>📈 NSE Bullish Pattern Scanner</h1>
<p>Selected timeframe: {timeframe_label} · Existing three-candle pattern plus 1–3 bullish impulse candles, 1–5 consolidation candles and a confirmed close breakout · NSE EQ stocks</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### Active scanner settings")
    st.write(f"**Timeframe:** {timeframe_label}")
    if settings.get("scheduler_enabled", True) and scheduler_running:
        st.success(f"Automatic scheduler ON · {timeframe_label}")
    elif settings.get("scheduler_enabled", True):
        st.error("Automatic scheduler could not start")
    else:
        st.warning("Automatic scheduler OFF in Global Settings")
    if automatic_runs:
        latest_auto_run = automatic_runs[0]
        st.caption(f"Last automatic scan: {latest_auto_run.get('started_at', 'Unknown')}")
        st.caption(
            f"Status: {latest_auto_run.get('status', 'unknown')} · "
            f"Matches: {latest_auto_run.get('matches_count', 0)} · "
            f"Telegram alerts: {latest_auto_run.get('alerts_sent', 0)}"
        )
    st.write("• Candle 1: must be bullish")
    st.write("• Candles 2 and 3: can be bullish or bearish")
    st.write("• Each of Candles 2 and 3 must have a smaller body than Candle 1")
    st.write("• Price: ₹150–₹3,000")
    st.write("• Third-candle volume: greater than 20,000")
    st.write("• Extra BUY setup: 1–3 bullish candles, then 1–5 smaller-body consolidation candles")
    st.write("• BUY trigger: a completed candle closes above the first bullish candle close")
    st.divider()
    st.caption("Change the timeframe in Global Settings.")
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")

@st.fragment(run_every="30s")
def render_automatic_scheduler_panel():
    recent_runs = get_pattern_scheduler_runs(limit=10)
    with st.expander("Automatic scheduler · recent scans", expanded=False):
        if recent_runs:
            auto_frame = pd.DataFrame([{
                "Started (IST)": row.get("started_at", ""),
                "Timeframe": row.get("timeframe", ""),
                "Candle close": row.get("candle_close", ""),
                "Status": row.get("status", ""),
                "Stocks scanned": row.get("scanned_count", 0),
                "Matches": row.get("matches_count", 0),
                "Telegram alerts": row.get("alerts_sent", 0),
            } for row in recent_runs])
            st.dataframe(auto_frame, use_container_width=True, hide_index=True)
            latest = recent_runs[0]
            if latest.get("matches"):
                st.caption("Latest automatic scan matches")
                st.dataframe(pd.DataFrame([{
                    "Signal type": "BREAKOUT BUY" if item.get("combination") else "3-candle pattern",
                    "Symbol": item.get("symbol", ""),
                    "Company": item.get("company", ""),
                    "Price": item.get("price", 0),
                    "Volume": item.get("volume", 0),
                    "Signal time": item.get("signal_time", ""),
                } for item in latest["matches"]]), use_container_width=True, hide_index=True)
            if latest.get("errors"):
                for error in latest["errors"][:10]:
                    st.warning(error)
        else:
            st.caption("The scheduler is waiting for the next completed candle in the selected timeframe.")


render_automatic_scheduler_panel()

st.subheader(f"Scan a trading date · {timeframe_label}")
minimum_date = now.date() - timedelta(days=config["max_history_days"])
selected_date = st.date_input("Trading date", value=now.date(), min_value=minimum_date, max_value=now.date())
if st.button(f"🔍 Scan {timeframe_label} patterns", type="primary", use_container_width=True):
    if selected_date.weekday() >= 5:
        st.warning("Choose an NSE trading day.")
    else:
        progress = st.progress(0, text="Preparing stock universe…")
        status = st.empty()
        def update(done, total):
            pct = int(done / total * 100) if total else 0
            progress.progress(pct, text=f"Scanning NSE EQ stocks: {done:,}/{total:,}")
            status.caption(f"Stocks checked: {done:,}/{total:,}")
        try:
            with st.spinner(f"Downloading completed {timeframe_label} candles and checking existing patterns plus breakout combinations…"):
                result = scan_nifty_patterns(selected_date, update, timeframe=timeframe)
            st.session_state["pattern_scan_result"] = result
            st.session_state["pattern_scan_date"] = selected_date.isoformat()
            st.session_state["pattern_scan_timeframe"] = timeframe
            st.success(f"Scanned {result['scanned']:,} eligible stocks · {len(result['matches'])} existing pattern match(es) · {len(result.get('breakout_matches', []))} breakout BUY setup(s) · {result.get('excluded_after_buy_alert', 0)} stock(s) skipped after today's BUY alert.")
        except Exception as exc:
            logging.exception("%s pattern scan failed", timeframe)
            st.error(f"Scan failed: {exc}")

result = st.session_state.get("pattern_scan_result")
result_timeframe = st.session_state.get("pattern_scan_timeframe")
if result and result_timeframe == timeframe:
    st.divider()
    st.subheader(f"Matches · {st.session_state.get('pattern_scan_date')} · {timeframe_label}")
    metrics = st.columns(3)
    metrics[0].metric("Stocks scanned", f"{result['scanned']:,}")
    metrics[1].metric("Pattern matches", len(result["matches"]))
    metrics[2].metric("Timeframe", timeframe_label)

    breakout_matches = result.get("breakout_matches", [])
    if breakout_matches:
        st.divider()
        st.subheader("Bullish breakout BUY alerts · 1–5 consolidation candles")
        breakout_frame = pd.DataFrame([{
            "Symbol": item.get("symbol", ""),
            "Company": item.get("company", ""),
            "Combination": f"{item.get('combination', 0)} bullish candle(s)",
            "Consolidation candles": item.get("consolidation_count", 0),
            "First bullish close": item.get("reference_price", 0),
            "Breakout close": item.get("price", 0),
            "Breakout volume": item.get("volume", 0),
            "Signal time": pd.Timestamp(item.get("signal_time")).strftime("%d %b %Y %H:%M"),
        } for item in breakout_matches])
        st.dataframe(breakout_frame, use_container_width=True, hide_index=True)
        if st.button("📨 Send breakout BUY alerts to Telegram", type="secondary"):
            from database import (
                claim_pattern_breakout_daily_alert,
                claim_pattern_scheduler_alert,
                finish_pattern_breakout_daily_alert,
                finish_pattern_scheduler_alert,
            )
            sent = 0
            skipped = 0
            failures = []
            with st.spinner("Sending breakout BUY alerts…"):
                for match in breakout_matches:
                    symbol = str(match.get("symbol", "")).strip().upper()
                    match_timeframe = str(match.get("timeframe", timeframe))
                    trade_date = str(match.get("trade_date", st.session_state.get("pattern_scan_date", "")))
                    signal_time = str(match.get("signal_time", ""))
                    alert_key = f"BREAKOUT|{match_timeframe}|{trade_date}|{symbol}|{signal_time}"
                    if not claim_pattern_breakout_daily_alert(
                        trade_date=trade_date,
                        symbol=symbol,
                        timeframe=match_timeframe,
                        signal_time=signal_time,
                        alert_key=alert_key,
                    ):
                        skipped += 1
                        continue
                    if not claim_pattern_scheduler_alert(
                        alert_key=alert_key,
                        timeframe=match_timeframe,
                        trade_date=trade_date,
                        symbol=symbol,
                        signal_time=signal_time,
                    ):
                        finish_pattern_breakout_daily_alert(trade_date, symbol, "sent")
                        skipped += 1
                        continue
                    try:
                        send_pattern_breakout_buy_alert(match)
                        finish_pattern_scheduler_alert(alert_key, "sent")
                        finish_pattern_breakout_daily_alert(trade_date, symbol, "sent")
                        sent += 1
                    except Exception as exc:
                        finish_pattern_scheduler_alert(alert_key, "failed", str(exc))
                        finish_pattern_breakout_daily_alert(trade_date, symbol, "failed", str(exc))
                        failures.append(f"{symbol}: {exc}")
            if sent:
                st.success(f"Sent {sent} breakout BUY alert(s).")
            if skipped:
                st.info(f"Skipped {skipped} alert(s) already sent or currently being sent.")
            for failure in failures[:10]:
                st.warning(failure)

    rejection_counts = result.get("rejection_counts", {})
    with st.expander("Rejected patterns · why setups failed"):
        rejection_labels = {
            "C1_NOT_BULLISH": "Candle 1 was bearish or neutral",
            "C2_BODY_NOT_SMALLER_THAN_C1": "Candle 2 body was not smaller than Candle 1",
            "C3_BODY_NOT_SMALLER_THAN_C1": "Candle 3 body was not smaller than Candle 1",
            "INVALID_CANDLES": "Three valid OHLC candles were not available",
        }
        if rejection_counts:
            rejected_frame = pd.DataFrame([
                {"Rejection reason": rejection_labels.get(code, code), "Stocks": count}
                for code, count in sorted(rejection_counts.items())
            ])
            st.dataframe(rejected_frame, use_container_width=True, hide_index=True)
        else:
            st.caption("No candle-pattern rejections were recorded for this scan.")
    if result["matches"]:
        frame = pd.DataFrame([{
            "Symbol": x["symbol"], "Company": x["company"],
            "Signal time": pd.Timestamp(x["signal_time"]).strftime("%d %b %Y %H:%M"),
            "Price": x["price"], "Third candle volume": x["volume"],
            "Candle 2": x["candle_directions"][1],
            "Candle 3": x["candle_directions"][2],
        } for x in result["matches"]])
        st.dataframe(frame, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Download CSV", frame.to_csv(index=False).encode("utf-8"),
            f"{timeframe}_pattern_matches_{st.session_state.get('pattern_scan_date')}.csv", "text/csv"
        )
        if st.button("📨 Send matching alerts to Telegram", type="secondary"):
            from database import claim_pattern_scheduler_alert, finish_pattern_scheduler_alert
            sent = 0
            skipped = 0
            failures = []
            with st.spinner("Sending pattern alerts…"):
                for match in result["matches"]:
                    symbol = str(match["symbol"]).strip().upper()
                    match_timeframe = str(match.get("timeframe", timeframe))
                    trade_date = str(match.get("trade_date", st.session_state.get("pattern_scan_date", "")))
                    signal_time = str(match.get("signal_time", ""))
                    alert_key = f"{match_timeframe}|{trade_date}|{symbol}|{signal_time}"
                    if not claim_pattern_scheduler_alert(
                        alert_key=alert_key,
                        timeframe=match_timeframe,
                        trade_date=trade_date,
                        symbol=symbol,
                        signal_time=signal_time,
                    ):
                        skipped += 1
                        continue
                    try:
                        send_pattern_alert(match)
                        finish_pattern_scheduler_alert(alert_key, "sent")
                        sent += 1
                    except Exception as exc:
                        finish_pattern_scheduler_alert(alert_key, "failed", str(exc))
                        failures.append(f"{symbol}: {exc}")
            if sent:
                st.success(f"Sent {sent} Telegram alerts.")
            if skipped:
                st.info(f"Skipped {skipped} alert(s) already sent or currently being sent by the automatic scheduler.")
            for failure in failures[:10]:
                st.warning(failure)
        labels = [f"{x['symbol']} · ₹{x['price']:.2f}" for x in result["matches"]]
        choice = st.selectbox("View matching stock chart", range(len(labels)), format_func=lambda i: labels[i])
        selected = result["matches"][choice]
        candles = pd.DataFrame(selected["candles"])
        candles["timestamp"] = pd.to_datetime(candles["timestamp"])
        fig = go.Figure(go.Candlestick(
            x=candles["timestamp"], open=candles["open"], high=candles["high"],
            low=candles["low"], close=candles["close"], name=timeframe_label,
            increasing_line_color="#16a34a", decreasing_line_color="#ef4444",
        ))
        if timeframe == "5m":
            marker_duration = pd.Timedelta(minutes=5)
        elif timeframe == "15m":
            marker_duration = pd.Timedelta(minutes=15)
        elif timeframe == "1h":
            marker_duration = pd.Timedelta(hours=1)
        else:
            marker_duration = pd.Timedelta(days=1)
        fig.add_vrect(
            x0=candles["timestamp"].iloc[0], x1=candles["timestamp"].iloc[-1] + marker_duration,
            fillcolor="#2563eb", opacity=0.12, line_width=0,
            annotation_text="Detected 3-candle pattern"
        )
        fig.update_layout(
            template="plotly_dark", height=520, xaxis_rangeslider_visible=False,
            title=f"{selected['symbol']} · {timeframe_label} pattern"
        )
        st.plotly_chart(fig, use_container_width=True)
        with st.expander("Pattern candle measurements"):
            st.json({"candles": selected["metrics"]})
    else:
        if not breakout_matches:
            st.info("No matching three-candle patterns or breakout BUY setups were found.")
        else:
            st.info("No existing three-candle pattern matches. Breakout BUY setups are listed above.")
    if result.get("errors"):
        with st.expander(f"Download warnings ({len(result['errors'])})"):
            for error in result["errors"][:30]:
                st.warning(error)
elif result and result_timeframe != timeframe:
    st.info("The saved scan belongs to a different timeframe. Run a new scan for the timeframe currently selected in Global Settings.")
else:
    st.info(f"Select a trading date and scan. Only completed {timeframe_label} candles are evaluated.")

st.caption("This is a research scanner, not an automatic order system. Confirm live price, liquidity and risk before trading.")
