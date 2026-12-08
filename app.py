import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from cloud_state import (
    claim_daily_buy_alert,
    configure_from_streamlit_secrets,
    finish_daily_buy_alert,
    is_configured as persistent_database_configured,
)
from global_settings import get_global_settings
from scanner import TIMEFRAME_CONFIG, scan_nifty_patterns
from scheduler import start_scheduler, scheduler_owned_elsewhere
from telegram_alerts import send_pattern_alert, send_pattern_breakout_buy_alert

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="NSE Bullish Pattern Scanner", page_icon="📈", layout="wide")

try:
    configure_from_streamlit_secrets(st.secrets)
except Exception:
    logging.exception("Could not read Streamlit secrets for persistent PostgreSQL.")
    configure_from_streamlit_secrets({})

try:
    scheduler_instance = start_scheduler()
    scheduler_running = bool(scheduler_instance and scheduler_instance.running)
except Exception:
    scheduler_running = False
    logging.exception("Could not start automatic pattern scheduler")

persistent_db_ready = persistent_database_configured()

settings = get_global_settings()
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
    if not persistent_db_ready:
        st.error("Persistent PostgreSQL is not configured. Automatic scheduler and breakout BUY alerts are disabled.")
        st.caption('Add DATABASE_URL in Streamlit app settings → Secrets. See the setup instructions in the app README.')
    elif settings.get("scheduler_enabled", True) and scheduler_running:
        st.success(f"Automatic scheduler ON · {timeframe_label}")
        st.caption("Scheduler ownership is protected by a PostgreSQL advisory lock.")
    elif settings.get("scheduler_enabled", True) and scheduler_owned_elsewhere():
        st.info("Another Streamlit process owns the single scheduler. This process will not start a duplicate.")
    elif settings.get("scheduler_enabled", True):
        st.error("Automatic scheduler could not start; check PostgreSQL connection and Cloud logs.")
    else:
        st.warning("Automatic scheduler OFF in Global Settings")
    st.write("• Candle 1: must be bullish")
    st.write("• Existing pattern: Candles 2 and 3 have smaller bodies")
    st.write("• Stock price: ₹150–₹3,000")
    st.write("• Signal candle volume: greater than 20,000")
    st.write("• Extra BUY setup: 1–3 bullish candles, then 1–5 smaller-body consolidation candles")
    st.write("• BUY trigger: a completed candle closes above the first bullish candle close")
    st.divider()
    st.caption("Change the timeframe in Global Settings.")
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")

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
            with st.spinner(
                f"Downloading completed {timeframe_label} candles and checking existing patterns plus breakout combinations…"
            ):
                result = scan_nifty_patterns(selected_date, update, timeframe=timeframe)
            st.session_state["pattern_scan_result"] = result
            st.session_state["pattern_scan_date"] = selected_date.isoformat()
            st.session_state["pattern_scan_timeframe"] = timeframe
            st.success(
                f"Scanned {result['scanned']:,} eligible stocks · "
                f"{len(result['matches'])} existing pattern match(es) · "
                f"{len(result.get('breakout_matches', []))} breakout BUY setup(s) · "
                f"{result.get('excluded_after_buy_alert', 0)} stock(s) skipped after today's BUY alert."
            )
        except Exception as exc:
            logging.exception("%s pattern scan failed", timeframe)
            st.error(f"Scan failed: {exc}")

result = st.session_state.get("pattern_scan_result")
result_timeframe = st.session_state.get("pattern_scan_timeframe")

if result and result_timeframe == timeframe:
    st.divider()
    st.subheader(f"Current Pattern Matches · {st.session_state.get('pattern_scan_date')} · {timeframe_label}")

    matches = result.get("matches", [])
    breakout_matches = result.get("breakout_matches", [])
    all_rows = []

    for item in matches:
        all_rows.append({
            "Signal": "EARLY PATTERN",
            "Symbol": item.get("symbol", ""),
            "Company": item.get("company", ""),
            "Setup": "1 bullish + 2 smaller-body candles",
            "Impulse candles": 1,
            "Consolidation candles": 2,
            "Reference close": None,
            "Signal close": item.get("price", 0),
            "Volume": item.get("volume", 0),
            "Signal time": pd.Timestamp(item.get("signal_time")).strftime("%d %b %Y %H:%M"),
        })

    for item in breakout_matches:
        impulse_count = int(item.get("impulse_count", item.get("combination", 0)))
        all_rows.append({
            "Signal": "BREAKOUT BUY",
            "Symbol": item.get("symbol", ""),
            "Company": item.get("company", ""),
            "Setup": f"{impulse_count} bullish candle(s) + consolidation",
            "Impulse candles": impulse_count,
            "Consolidation candles": int(item.get("consolidation_count", 0)),
            "Reference close": float(item.get("reference_price", 0)),
            "Signal close": float(item.get("price", 0)),
            "Volume": int(item.get("volume", 0)),
            "Signal time": pd.Timestamp(item.get("signal_time")).strftime("%d %b %Y %H:%M"),
        })

    if all_rows:
        current_matches_frame = pd.DataFrame(all_rows)
        st.dataframe(current_matches_frame, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Download current matches CSV",
            current_matches_frame.to_csv(index=False).encode("utf-8"),
            f"{timeframe}_current_pattern_matches_{st.session_state.get('pattern_scan_date')}.csv",
            "text/csv",
        )
    else:
        st.info("No current pattern matches or breakout BUY setups were found.")

    if breakout_matches and not persistent_db_ready:
        st.warning("Breakout BUY alerts are disabled until DATABASE_URL is configured. This prevents duplicate alerts after Community Cloud restarts.")
    elif breakout_matches and st.button("📨 Send breakout BUY alerts to Telegram", type="secondary"):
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
                try:
                    claimed = claim_daily_buy_alert(
                        trade_date=trade_date,
                        symbol=symbol,
                        timeframe=match_timeframe,
                        signal_time=signal_time,
                        alert_key=alert_key,
                    )
                except Exception as exc:
                    failures.append(f"{symbol}: persistent database check failed; BUY alert was not sent: {exc}")
                    continue
                if not claimed:
                    skipped += 1
                    continue
                try:
                    send_pattern_breakout_buy_alert(match)
                    finish_daily_buy_alert(trade_date, symbol, "sent")
                    sent += 1
                except Exception as exc:
                    try:
                        finish_daily_buy_alert(
                            trade_date,
                            symbol,
                            "uncertain",
                            f"Delivery could not be verified; duplicate blocked for today: {exc}",
                        )
                    except Exception:
                        logging.exception("Could not update the persistent BUY status for %s", symbol)
                    failures.append(f"{symbol}: delivery status uncertain; suppressed for today.")
        if sent:
            st.success(f"Sent {sent} breakout BUY alert(s).")
        if skipped:
            st.info(f"Skipped {skipped} BUY alert(s): this stock already has a sent, in-progress or uncertain alert for today.")
        for failure in failures[:10]:
            st.warning(failure)

    if matches:
        if st.button("📨 Send existing pattern notifications to Telegram", type="secondary"):
            from database import claim_pattern_scheduler_alert, finish_pattern_scheduler_alert
            sent = 0
            skipped = 0
            failures = []
            with st.spinner("Sending pattern notifications…"):
                for match in matches:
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
                st.success(f"Sent {sent} pattern notification(s).")
            if skipped:
                st.info(f"Skipped {skipped} notification(s) already sent or currently being sent.")
            for failure in failures[:10]:
                st.warning(failure)

        labels = [f"{item['symbol']} · ₹{item['price']:.2f}" for item in matches]
        choice = st.selectbox("View matching stock chart", range(len(labels)), format_func=lambda index: labels[index])
        selected = matches[choice]
        candles = pd.DataFrame(selected["candles"])
        candles["timestamp"] = pd.to_datetime(candles["timestamp"])
        fig = go.Figure(go.Candlestick(
            x=candles["timestamp"],
            open=candles["open"],
            high=candles["high"],
            low=candles["low"],
            close=candles["close"],
            name=timeframe_label,
            increasing_line_color="#16a34a",
            decreasing_line_color="#ef4444",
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
            x0=candles["timestamp"].iloc[0],
            x1=candles["timestamp"].iloc[-1] + marker_duration,
            fillcolor="#2563eb",
            opacity=0.12,
            line_width=0,
            annotation_text="Detected 3-candle pattern",
        )
        fig.update_layout(
            template="plotly_dark",
            height=520,
            xaxis_rangeslider_visible=False,
            title=f"{selected['symbol']} · {timeframe_label} pattern",
        )
        st.plotly_chart(fig, use_container_width=True)
        with st.expander("Pattern candle measurements"):
            st.json({"candles": selected["metrics"]})

    if result.get("errors"):
        with st.expander(f"Download warnings ({len(result['errors'])})"):
            for error in result["errors"][:30]:
                st.warning(error)

elif result and result_timeframe != timeframe:
    st.info("The saved scan belongs to a different timeframe. Run a new scan for the timeframe currently selected in Global Settings.")
else:
    st.info(f"Select a trading date and scan. Only completed {timeframe_label} candles are evaluated.")

st.caption("This is a research scanner, not an automatic order system. Confirm live price, liquidity and risk before trading.")
