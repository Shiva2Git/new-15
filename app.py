import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import init_db
from scheduler import start_scheduler
from gapup_5m_pattern import scan_gapup_5m_patterns, MAX_INTRADAY_LOOKBACK_DAYS, fetch_gapup_5m_chart

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="Gap-up 5m Pattern Scanner", page_icon="📈", layout="wide")
init_db()
scheduler = start_scheduler()
now = datetime.now(IST)

st.markdown("""
<style>
.stApp{background:#0b1120}
[data-testid="stSidebar"]{background:#111a2e}
.hero{padding:22px 26px;border:1px solid #263653;border-radius:16px;background:linear-gradient(120deg,#14243d,#101827);margin-bottom:16px}
.hero h1{margin:0;color:#f4f7fb;font-size:28px}
.hero p{color:#9fb0c8;margin:8px 0 0}
[data-testid="stMetric"]{background:#111c30;border:1px solid #263653;padding:14px;border-radius:12px}
</style>
<div class="hero">
<h1>📈 Gap-up 5-Minute Pattern Scanner</h1>
<p>Nifty 500 EQ · Opening gap-up · Two bullish impulse candles · Third-candle lower-wick rejection</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### Scanner rules")
    st.write("• Universe: Nifty 500 · EQ")
    st.write("• Timeframe: 5-minute candles only")
    st.write("• Candle 1: opens above previous close and closes bullish")
    st.write("• Candle 2: bullish and closes above Candle 1 close")
    st.write("• Candle 3: long lower wick and close near candle high")
    st.write("• Accepts both low-sweep and non-sweep rejection")
    st.divider()
    st.caption("Data: Yahoo Finance OHLCV")
    st.caption("Historical intraday availability: about 60 days")
    st.caption("Scheduler: running" if scheduler.running else "Scheduler: stopped")
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")

st.markdown("### Select trading date")
min_date = now.date() - timedelta(days=MAX_INTRADAY_LOOKBACK_DAYS - 1)
selected_date = st.date_input(
    "Trading date",
    value=now.date(),
    min_value=min_date,
    max_value=now.date(),
    help="Yahoo Finance 5-minute history is generally available for approximately the last 60 days.",
)
fetch_col, info_col = st.columns([1, 3])
with fetch_col:
    fetch_clicked = st.button("⚡ Scan selected date", type="primary", width="stretch")
with info_col:
    st.caption("The dashboard scan uses the same three-candle detector as the live Telegram scanner. Historical scans do not send Telegram alerts.")

if fetch_clicked:
    if selected_date.weekday() >= 5:
        st.warning("Choose an NSE trading day.")
    else:
        st.markdown("#### Market-data download")
        download_bar = st.progress(0, text="Waiting to download candle data…")
        download_status = st.empty()
        st.markdown("#### Stock pattern scan")
        scan_bar = st.progress(0, text="Waiting for market data…")
        scan_status = st.empty()

        def update(phase, done, total):
            pct = int(done / total * 100) if total else 0
            if phase == "download":
                download_bar.progress(
                    pct,
                    text=f"Downloading 5-minute and daily candles: {pct}% · batch {done}/{total}",
                )
                download_status.caption(
                    f"Market-data batches completed: {done:,}/{total:,} ({pct}%)"
                )
            elif phase == "scan":
                scan_bar.progress(
                    pct,
                    text=f"Checking stock patterns: {pct}% · {done:,}/{total:,} stocks",
                )
                scan_status.caption(
                    f"Stocks checked: {done:,}/{total:,} ({pct}%)"
                )
        try:
            with st.spinner(f"Checking the first three 5-minute candles for {selected_date:%d %b %Y}…"):
                result = scan_gapup_5m_patterns(
                    trade_date=selected_date,
                    progress_callback=update,
                    send_alerts=False,
                    historical=True,
                )
            st.session_state["gapup_scan_date"] = selected_date.isoformat()
            st.session_state["gapup_scan_results"] = result["matches"]
            st.session_state["gapup_scan_count"] = result["scanned"]
            st.session_state["gapup_scan_universe"] = result["universe_count"]
            st.session_state["gapup_scan_errors"] = result["errors"]
            st.success(f"Checked {result['scanned']:,} stocks · Found {len(result['matches'])} matching patterns.")
        except Exception as exc:
            logging.exception("Manual gap-up 5m scan failed")
            st.error(f"Scan failed: {exc}")

result_date = st.session_state.get("gapup_scan_date")
results = st.session_state.get("gapup_scan_results", [])
if result_date:
    st.markdown(f"### Results · {date.fromisoformat(result_date):%A, %d %B %Y}")
    st.caption(f"{st.session_state.get('gapup_scan_count', 0):,} / {st.session_state.get('gapup_scan_universe', 0):,} stocks checked · 5-minute opening pattern")
    if results:
        frame = pd.DataFrame(results)
        metrics = st.columns(4)
        metrics[0].metric("Matching stocks", len(frame))
        metrics[1].metric("Low-sweep rejection", int((frame["pattern_type"] == "LOW_SWEEP_REJECTION").sum()))
        metrics[2].metric("Wick rejection", int((frame["pattern_type"] == "LOWER_WICK_REJECTION").sum()))
        metrics[3].metric("Average opening gap", f"{frame['gap_pct'].mean():.2f}%")
        view = frame[["symbol", "company", "pattern_type", "gap_pct", "previous_close", "gap_open", "third_lower_wick", "third_close_location_pct", "signal_time"]].copy()
        view.columns = ["Symbol", "Company", "Pattern", "Gap %", "Previous close", "Opening price", "3rd lower wick", "3rd close location %", "Signal time"]
        st.dataframe(view, width="stretch", hide_index=True, column_config={
            "Gap %": st.column_config.NumberColumn(format="%.2f%%"),
            "Previous close": st.column_config.NumberColumn(format="₹%.2f"),
            "Opening price": st.column_config.NumberColumn(format="₹%.2f"),
            "3rd lower wick": st.column_config.NumberColumn(format="%.2f"),
            "3rd close location %": st.column_config.NumberColumn(format="%.1f%%"),
        })
        st.download_button(
            "⬇️ Download results",
            frame.drop(columns=["candles"], errors="ignore").to_csv(index=False).encode("utf-8"),
            f"gapup_5m_patterns_{result_date}.csv",
            "text/csv",
        )

        st.markdown("### Stock chart")
        choices = {
            f"{row['symbol']} · {row['pattern_type'].replace('_', ' ').title()}": idx
            for idx, row in enumerate(results)
        }
        selected_label = st.selectbox("Choose a matching stock", list(choices))
        selected_signal = results[choices[selected_label]]
        chart_key = (selected_signal["symbol"], result_date)
        if st.button("📊 Load selected stock chart", type="secondary"):
            with st.spinner(f"Loading {selected_signal['symbol']} 5-minute candles…"):
                try:
                    candles, source = fetch_gapup_5m_chart(selected_signal["symbol"], date.fromisoformat(result_date))
                    if candles.empty:
                        st.warning("No chart candles were returned for this stock and date.")
                    else:
                        st.session_state["gapup_chart_data"] = candles
                        st.session_state["gapup_chart_key"] = chart_key
                        st.session_state["gapup_chart_source"] = source
                        st.session_state["gapup_chart_signal"] = selected_signal
                except Exception as exc:
                    logging.exception("Gap-up stock chart load failed")
                    st.error(f"Chart load failed: {exc}")

        candles = st.session_state.get("gapup_chart_data")
        if candles is not None and not candles.empty and st.session_state.get("gapup_chart_key") == chart_key:
            signal = st.session_state["gapup_chart_signal"]
            fig = go.Figure(data=[go.Candlestick(
                x=candles["timestamp"], open=candles["open"], high=candles["high"],
                low=candles["low"], close=candles["close"], name="5m candles",
                increasing_line_color="#16a34a", decreasing_line_color="#ef4444",
            )])
            fig.add_trace(go.Bar(
                x=candles["timestamp"], y=candles["volume"], name="Volume",
                marker_color=["#16a34a" if c >= o else "#ef4444" for o, c in zip(candles["open"], candles["close"])],
                opacity=0.45, yaxis="y2",
            ))
            fig.add_hline(y=float(signal["previous_close"]), line_dash="dash", line_color="#f59e0b",
                          annotation_text="Previous close")
            fig.add_vrect(
                x0=pd.Timestamp(f"{result_date} 09:15:00", tz=IST),
                x1=pd.Timestamp(f"{result_date} 09:30:00", tz=IST),
                fillcolor="#2563eb", opacity=0.10, line_width=0,
                annotation_text="Pattern candles", annotation_position="top left",
            )
            fig.update_layout(
                title=f"{signal['symbol']} · 5m · {result_date}",
                template="plotly_dark", height=680, xaxis_rangeslider_visible=False,
                paper_bgcolor="#0b1220", plot_bgcolor="#0f172a",
                yaxis={"title":"Price (₹)", "domain":[0.25,1]},
                yaxis2={"title":"Volume", "overlaying":"y", "side":"right", "domain":[0,0.18]},
                legend={"orientation":"h", "y":1.02},
            )
            st.plotly_chart(fig, width="stretch")
            st.caption(f"Chart source: {st.session_state.get('gapup_chart_source', 'Yahoo Finance')} · Blue region highlights the three candles used by the detector.")
            st.markdown("#### Pattern candle values")
            candle_rows = pd.DataFrame(signal["candles"], index=["09:15–09:20", "09:20–09:25", "09:25–09:30"])
            st.dataframe(candle_rows, width="stretch")
    else:
        st.info("No matching gap-up three-candle patterns were found on this date.")
    errors = st.session_state.get("gapup_scan_errors", [])
    if errors:
        with st.expander(f"Scan warnings ({len(errors)})"):
            for error in errors[:30]:
                st.warning(error)
else:
    st.info("Choose a trading date and press Scan selected date. Matching stocks will appear here with their 5-minute charts.")

st.caption("Historical 5-minute data availability is limited by Yahoo Finance. Dates older than the available intraday window cannot be rescanned unless a local candle archive is added.")
