import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from global_settings import get_global_settings
from scanner import TIMEFRAME_CONFIG, scan_nifty_patterns
from telegram_alerts import send_pattern_alert

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="NSE Bullish Pattern Scanner", page_icon="📈", layout="wide")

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
<p>Selected timeframe: {timeframe_label} · Candle 1 bullish, followed by two smaller-body candles of either colour · NSE EQ stocks</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### Active scanner settings")
    st.write(f"**Timeframe:** {timeframe_label}")
    st.write("• Candle 1: must be bullish")
    st.write("• Candles 2 and 3: can be bullish or bearish")
    st.write("• Each of Candles 2 and 3 must have a smaller body than Candle 1")
    st.write("• Price: ₹150–₹3,000")
    st.write("• Third-candle volume: greater than 20,000")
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
            with st.spinner(f"Downloading completed {timeframe_label} candles and checking the latest three-candle sequence…"):
                result = scan_nifty_patterns(selected_date, update, timeframe=timeframe)
            st.session_state["pattern_scan_result"] = result
            st.session_state["pattern_scan_date"] = selected_date.isoformat()
            st.session_state["pattern_scan_timeframe"] = timeframe
            st.success(f"Scanned {result['scanned']:,} stocks · {len(result['matches'])} matches.")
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
            sent = 0
            failures = []
            with st.spinner("Sending pattern alerts…"):
                for match in result["matches"]:
                    try:
                        send_pattern_alert(match)
                        sent += 1
                    except Exception as exc:
                        failures.append(f"{match['symbol']}: {exc}")
            if sent:
                st.success(f"Sent {sent} Telegram alerts.")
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
        st.info("No matching three-candle patterns were found.")
    if result.get("errors"):
        with st.expander(f"Download warnings ({len(result['errors'])})"):
            for error in result["errors"][:30]:
                st.warning(error)
elif result and result_timeframe != timeframe:
    st.info("The saved scan belongs to a different timeframe. Run a new scan for the timeframe currently selected in Global Settings.")
else:
    st.info(f"Select a trading date and scan. Only completed {timeframe_label} candles are evaluated.")

st.caption("This is a research scanner, not an automatic order system. Confirm live price, liquidity and risk before trading.")
