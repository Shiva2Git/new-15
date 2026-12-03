import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import init_db
from scheduler import start_scheduler
from bullish_pattern_scanner import scan_bullish_patterns, MIN_PRICE, MAX_PRICE
from market_fall_manipulation_scanner import scan_market_fall_patterns
from global_settings import get_selected_timeframes, get_bullish_manipulation_pattern_enabled, get_market_fall_manipulation_pattern_enabled, get_both_patterns_enabled, get_enabled_pattern_scanners
from stock_chart import fetch_selected_stock_candles

IST = ZoneInfo("Asia/Kolkata")
logging.basicConfig(level=logging.INFO)
st.set_page_config(page_title="Nifty 500 Bullish Pattern Scanner", page_icon="📈", layout="wide")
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
</style>
<div class="hero">
<h1>📈 Nifty 500 Bullish Pattern Scanner</h1>
<p>One three-candle bullish continuation pattern · selected timeframe only · completed candles only.</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("### Scan rules")
    st.write("• Universe: Nifty 500 · EQ")
    selected_timeframes = get_selected_timeframes()
    pattern_enabled = get_bullish_manipulation_pattern_enabled()
    market_fall_enabled = get_market_fall_manipulation_pattern_enabled()
    both_enabled = get_both_patterns_enabled()
    effective = get_enabled_pattern_scanners()
    st.write("• Bullish impulse/manipulation scanner: " + ("ON" if pattern_enabled else "OFF"))
    st.write("• Both Patterns override: " + ("ON" if both_enabled else "OFF"))
    st.write("• Market Fall/manipulation/breakout scanner: " + ("ON" if effective["market_fall"] else "OFF"))
    st.write("• Active pattern timeframe: " + ", ".join(selected_timeframes))
    st.write("• All Nifty 500 EQ stocks are scanned")
    st.write(f"• Stock price: ₹{MIN_PRICE:,.0f}–₹{MAX_PRICE:,.0f} (third candle close)")
    st.write("• One three-candle pattern only")
    st.write("• Only completed candles are evaluated")
    st.write("• Third candle volume: > 20,000 shares")
    st.write("• No gain shortlist or secondary timeframe confirmation")
    st.divider()
    st.caption("Data: Yahoo Finance intraday OHLCV")
    st.caption("Scheduler: running" if scheduler.running else "Scheduler: stopped")
    st.caption(f"India time: {now:%d %b %Y, %I:%M:%S %p}")

st.markdown("### Select trading date")
selected_date = st.date_input("Trading date", value=now.date(), max_value=now.date())
if st.button("⚡ Fetch Enabled Pattern Stocks", type="primary", width="stretch"):
    effective = get_enabled_pattern_scanners()
    if not effective["bullish"] and not effective["market_fall"]:
        st.info("All pattern scanners are OFF. Enable a scanner in Global Settings.")
    elif selected_date.weekday() >= 5:
        st.warning("Choose an NSE trading day.")
    else:
        bar = st.progress(0, text="Preparing Nifty 500 EQ scan…")
        status = st.empty()
        def update(done, total):
            pct = int(done / total * 100) if total else 0
            bar.progress(pct, text=f"Scanning stock/timeframe combinations: {done}/{total}")
            status.caption(f"{pct}% complete")
        try:
            enabled_names, combined_results, scanned_counts = [], [], []
            selected_scan_timeframes = list(get_selected_timeframes())
            with st.spinner(f"Reviewing completed candles for {selected_date:%d %b %Y}…"):
                if effective["bullish"]:
                    result = scan_bullish_patterns(selected_date, update, send_alerts=False, force_enabled=True)
                    combined_results.extend(result["results"])
                    scanned_counts.append(result["scanned"])
                    enabled_names.append("Bullish Impulse")
                if effective["market_fall"]:
                    result = scan_market_fall_patterns(selected_date, update, send_alerts=False, force_enabled=True)
                    combined_results.extend(result["results"])
                    scanned_counts.append(result["scanned"])
                    enabled_names.append("Market Fall Breakout")
            combined_results.sort(key=lambda row: (row.get("symbol", ""), str(row.get("signal_time", "")), row.get("pattern", "")))
            st.session_state["pattern_scan_date"] = selected_date.isoformat()
            st.session_state["pattern_scan_results"] = combined_results
            st.session_state["pattern_scan_count"] = max(scanned_counts, default=0)
            st.session_state["pattern_scan_timeframes"] = selected_scan_timeframes
            st.success(f"Ran {', '.join(enabled_names)}; checked {max(scanned_counts, default=0):,} stocks per scanner and found {len(combined_results)} signals.")
        except Exception as exc:
            logging.exception("Manual pattern scan failed")
            st.error(f"Scan failed: {exc}")

current_timeframes = list(get_selected_timeframes())
saved_timeframes = st.session_state.get("pattern_scan_timeframes")
if saved_timeframes is not None and list(saved_timeframes) != current_timeframes:
    for key in ("pattern_scan_date", "pattern_scan_results", "pattern_scan_count",
                "pattern_scan_timeframes", "pattern_chart_data", "pattern_chart_signal",
                "pattern_chart_symbol", "pattern_chart_timeframe", "pattern_chart_source"):
        st.session_state.pop(key, None)
    st.info("Global timeframe changed. Previous scan results were cleared; fetch again to scan the newly selected timeframe.")

result_date = st.session_state.get("pattern_scan_date")
results = st.session_state.get("pattern_scan_results", [])
if result_date:
    st.markdown(f"### Results · {date.fromisoformat(result_date):%A, %d %B %Y}")
    st.caption(f"{st.session_state.get('pattern_scan_count', 0):,} stock/timeframe combinations checked · Timeframes: {', '.join(st.session_state.get('pattern_scan_timeframes', []))}")
    if results:
        frame = pd.DataFrame(results)
        metrics = st.columns(4)
        metrics[0].metric("Signals", len(frame))
        metrics[1].metric("Unique stocks", frame["symbol"].nunique())
        active_tf = current_timeframes[0]
        metrics[2].metric(f"{active_tf} signals", int((frame["timeframe"] == active_tf).sum()))
        metrics[3].metric("Other timeframe signals", int((frame["timeframe"] != active_tf).sum()))
        if "breakout_level" not in frame.columns:
            frame["breakout_level"] = frame.get("manipulation_high", pd.Series(index=frame.index, dtype=float))
        if "volume" not in frame.columns:
            frame["volume"] = 0
        view = frame[["symbol", "company", "timeframe", "pattern", "price", "breakout_level", "volume", "signal_time"]].copy()
        view.columns = ["Symbol", "Company", "Timeframe", "Pattern", "Price (₹)", "Breakout (₹)", "Volume", "Signal time"]
        st.dataframe(view, width="stretch", hide_index=True, column_config={
            "Price (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Breakout (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Volume": st.column_config.NumberColumn(format="%d"),
        })
        st.download_button("⬇️ Download results", frame.to_csv(index=False).encode("utf-8"),
                           f"bullish_patterns_{result_date}.csv", "text/csv")

        st.markdown("### Stock chart")
        choices = {
            f"{row['symbol']} · {row['timeframe']} · {row['signal_time']}": idx
            for idx, row in enumerate(results)
        }
        selected_label = st.selectbox(
            "Select a signal to view its chart", list(choices),
            key="dashboard_chart_selection",
        )
        selected_signal = results[choices[selected_label]]
        chart_identity = (
            selected_signal["symbol"], selected_signal["timeframe"],
            str(selected_signal["signal_time"]), result_date,
        )
        loaded_identity = st.session_state.get("pattern_chart_identity")
        if loaded_identity != chart_identity:
            with st.spinner(f"Loading {selected_signal['symbol']} chart…"):
                try:
                    candles, source = fetch_selected_stock_candles(
                        selected_signal["symbol"], date.fromisoformat(result_date),
                        timeframe=selected_signal["timeframe"],
                    )
                    if candles.empty:
                        st.session_state.pop("pattern_chart_data", None)
                        st.warning("No chart candles were returned for this stock and timeframe.")
                    else:
                        st.session_state["pattern_chart_data"] = candles
                        st.session_state["pattern_chart_symbol"] = selected_signal["symbol"]
                        st.session_state["pattern_chart_timeframe"] = selected_signal["timeframe"]
                        st.session_state["pattern_chart_source"] = source
                        st.session_state["pattern_chart_signal"] = selected_signal
                        st.session_state["pattern_chart_identity"] = chart_identity
                except Exception as exc:
                    logging.exception("Pattern stock chart load failed")
                    st.error(f"Chart load failed: {exc}")

        candles = st.session_state.get("pattern_chart_data")
        if candles is not None and not candles.empty:
            chart_symbol = st.session_state["pattern_chart_symbol"]
            chart_tf = st.session_state["pattern_chart_timeframe"]
            chart_signal = st.session_state["pattern_chart_signal"]
            chart = candles.copy()
            chart["candle_color"] = [
                "#16a34a" if float(close) >= float(open_price) else "#ef4444"
                for open_price, close in zip(chart["open"], chart["close"])
            ]
            fig = go.Figure()
            fig.add_trace(go.Candlestick(
                x=chart["timestamp"], open=chart["open"], high=chart["high"],
                low=chart["low"], close=chart["close"], name=f"{chart_tf} candles",
                increasing_line_color="#16a34a", decreasing_line_color="#ef4444",
            ))
            pattern_points = []
            impulse_time = chart_signal.get("impulse_time") or chart_signal.get("reference_candle_1_time") or chart_signal.get("fall_time")
            if impulse_time is not None:
                pattern_points.append(("Buyer impulse", impulse_time, "#60a5fa"))
            for phase_number, phase_candle in enumerate(chart_signal.get("manipulation_candles", []), start=1):
                pattern_points.append((
                    f"Manipulation {phase_number}",
                    phase_candle.get("time"),
                    "#fbbf24" if phase_number == len(chart_signal.get("manipulation_candles", [])) else "#a78bfa",
                ))
            # Backward-compatible fallback for any older saved scan results.
            if not chart_signal.get("manipulation_candles"):
                for label, raw_time, color in (
                    ("Manipulation 1", chart_signal.get("reference_candle_2_time"), "#a78bfa"),
                    ("Manipulation 2", chart_signal.get("signal_time"), "#fbbf24"),
                ):
                    pattern_points.append((label, raw_time, color))
            for label, raw_time, color in pattern_points:
                if raw_time is None:
                    continue
                stamp = pd.Timestamp(raw_time)
                stamp = stamp.tz_localize(IST) if stamp.tzinfo is None else stamp.tz_convert(IST)
                chart_times = pd.to_datetime(chart["timestamp"])
                chart_times = chart_times.dt.tz_localize(IST) if chart_times.dt.tz is None else chart_times.dt.tz_convert(IST)
                matches = chart[chart_times == stamp]
                if not matches.empty:
                    point = matches.iloc[0]
                    fig.add_trace(go.Scatter(
                        x=[point["timestamp"]], y=[point["high"]],
                        mode="markers+text", text=[label], textposition="top center",
                        marker={"symbol": "triangle-down", "size": 11, "color": color},
                        name=label,
                    ))
            fig.add_hline(y=float(chart_signal["breakout_level"]), line_dash="dash",
                          line_color="#f59e0b", annotation_text="Manipulation high")
            fig.add_trace(go.Bar(
                x=chart["timestamp"], y=chart["volume"], name="Volume",
                marker_color=chart["candle_color"], opacity=0.55, yaxis="y2",
            ))
            fig.update_layout(
                title=f"{chart_symbol} · {chart_tf} · {result_date}",
                template="plotly_dark", height=680, xaxis_rangeslider_visible=False,
                paper_bgcolor="#0b1220", plot_bgcolor="#0f172a",
                yaxis={"title": "Price (₹)", "side": "right", "domain": [0.28, 1]},
                yaxis2={"title": "Volume", "overlaying": "y", "side": "left",
                        "domain": [0, 0.20], "showgrid": False},
                legend={"orientation": "h", "y": 1.02},
                hovermode="x unified",
            )
            st.plotly_chart(fig, width="stretch")
            st.caption(
                f"Chart source: {st.session_state.get('pattern_chart_source', 'Unknown')} · "
                "The three pattern candles are marked on the chart."
            )
    else:
        st.info("No enabled pattern matched the selected timeframe on this date.")
else:
    st.info("Press Fetch to scan the selected timeframes from Global Settings. The live scheduler uses the same selection.")

st.caption("The scanner uses only the timeframe shown in Global Settings. Historical 5m/15m Yahoo Finance data has a shorter retention window than 1h data.")
