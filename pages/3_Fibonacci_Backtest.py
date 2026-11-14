from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from constant import angelone_configured
from database import get_available_dates, get_watchlist
from fib_strategy import FIB_LEVELS, detect_bullish_sweeps, normalize_candle_rows

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="Fibonacci Backtest", page_icon="🧪", layout="wide")

st.title("🧪 Fibonacci Growth Backtest")
st.caption(
    "Test the same opening-range Fibonacci sweep rule used by the live monitor. "
    "This is a historical research tool, not a live signal or a guarantee of future returns."
)

st.info(
    "Signal rule: use the saved 9:15–9:30 opening candle high/low to calculate 0.50, "
    "0.618 and 0.786 retracement levels. A signal occurs when a later completed 15-minute "
    "candle trades below a level and closes back above it. Growth is measured only using "
    "candles after that signal on the same trading day."
)

saved_dates = sorted(get_available_dates())
if not saved_dates:
    st.warning(
        "No saved opening watchlists found yet. First run the main dashboard's "
        "Fetch Selected Date scan. Backtest uses those saved qualifying stocks."
    )
    st.stop()

available_dates = [date.fromisoformat(value) for value in saved_dates]
minimum_saved = min(available_dates)
maximum_saved = max(available_dates)

with st.container(border=True):
    st.subheader("Backtest settings")
    c1, c2 = st.columns(2)
    with c1:
        date_range = st.date_input(
            "Backtest date range",
            value=(max(minimum_saved, maximum_saved - timedelta(days=6)), maximum_saved),
            min_value=minimum_saved,
            max_value=maximum_saved,
            help="Only dates with a saved opening watchlist can be tested.",
        )
    with c2:
        growth_target = st.number_input(
            "Growth target after signal (%)",
            min_value=0.1,
            max_value=20.0,
            value=1.0,
            step=0.1,
            help="A signal counts as a growth-target hit if a later 15-minute candle reaches this upside from the signal close.",
        )

    if not isinstance(date_range, (tuple, list)) or len(date_range) != 2:
        st.warning("Select both a start date and an end date.")
        st.stop()

    start_date, end_date = date_range
    if start_date > end_date:
        st.error("Start date must be on or before end date.")
        st.stop()

    eligible_dates = [d for d in available_dates if start_date <= d <= end_date]
    st.caption(
        f"Saved trading dates in range: {len(eligible_dates)} · "
        f"Watchlist stocks across those dates will be tested."
    )

    stock_pool = sorted({
        row["symbol"]
        for day in eligible_dates
        for row in get_watchlist(day.isoformat())
    })
    selected_symbols = st.multiselect(
        "Stocks to test",
        options=stock_pool,
        default=stock_pool,
        help="Leave all selected to test every stock saved in the chosen date range.",
    )

    provider_label = "Angel One SmartAPI" if angelone_configured() else "Yahoo Finance fallback"
    st.caption(f"Historical data source: {provider_label}")
    run = st.button("▶ Run Fibonacci Backtest", type="primary", use_container_width=True, disabled=not eligible_dates or not selected_symbols)

def fetch_candles(symbol, trade_day, token=None):
    if angelone_configured():
        if not token:
            raise RuntimeError("Angel One NSE instrument token is missing.")
        end_time = datetime.combine(trade_day, time(15, 31), tzinfo=IST)
        raw = get_15m_candles(symbol, token, trade_day, end_time)
        return normalize_candle_rows(raw, IST)

    data = yf.download(
        f"{symbol}.NS",
        start=trade_day.isoformat(),
        end=(trade_day + timedelta(days=1)).isoformat(),
        interval="15m",
        auto_adjust=False,
        prepost=False,
        progress=False,
        threads=False,
        timeout=25,
    )
    if data is None or data.empty:
        return []
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    data = data.dropna(subset=["Open", "High", "Low", "Close"])
    rows = []
    for stamp, candle in data.iterrows():
        ts = pd.Timestamp(stamp)
        ts = ts.tz_localize(IST) if ts.tzinfo is None else ts.tz_convert(IST)
        rows.append({
            "timestamp": ts,
            "open": float(candle["Open"]),
            "high": float(candle["High"]),
            "low": float(candle["Low"]),
            "close": float(candle["Close"]),
            "volume": int(candle.get("Volume", 0) or 0),
        })
    return rows

if run:
    if not selected_symbols:
        st.warning("Select at least one stock.")
    else:
        work = []
        for day in eligible_dates:
            for row in get_watchlist(day.isoformat()):
                if row["symbol"] in selected_symbols:
                    work.append((day, row))

        token_map = {}
        errors = []
        if angelone_configured():
            try:
                token_map = get_nse_eq_token_map(sorted(set(symbol for _, row in work for symbol in [row["symbol"]])))
            except Exception as exc:
                st.error(f"Could not load Angel One instrument master: {exc}")
                st.stop()

        progress = st.progress(0, text="Preparing historical backtest...")
        status = st.empty()
        results = []
        checked = 0

        for index, (trade_day, stock) in enumerate(work, start=1):
            symbol = stock["symbol"]
            status.caption(f"{index}/{len(work)} · {symbol} · {trade_day:%d %b %Y}")
            try:
                candles = fetch_candles(symbol, trade_day, token_map.get(symbol))
                day_candles = [
                    candle for candle in candles
                    if candle["timestamp"].date() == trade_day
                    and time(9, 30) <= candle["timestamp"].time() < time(15, 30)
                    and candle["timestamp"] + timedelta(minutes=15)
                    <= datetime.combine(trade_day, time(15, 30), tzinfo=IST)
                ]
                checked += 1
                opening_high = float(stock["high"])
                opening_low = float(stock["low"])
                fib_levels = {
                    ratio: opening_high - (opening_high - opening_low) * ratio
                    for ratio in FIB_LEVELS
                }

                for signal_candle in day_candles:
                    signals = detect_bullish_sweeps(signal_candle, fib_levels)
                    if not signals:
                        continue
                    later = [
                        candle for candle in day_candles
                        if candle["timestamp"] > signal_candle["timestamp"]
                    ]
                    if not later:
                        continue

                    for signal in signals:
                        entry = float(signal["candle_close"])
                        later_high = max(float(candle["high"]) for candle in later)
                        later_low = min(float(candle["low"]) for candle in later)
                        final_close = float(later[-1]["close"])
                        max_growth = ((later_high - entry) / entry) * 100 if entry else 0.0
                        max_drawdown = ((later_low - entry) / entry) * 100 if entry else 0.0
                        close_return = ((final_close - entry) / entry) * 100 if entry else 0.0
                        results.append({
                            "Date": trade_day.isoformat(),
                            "Symbol": symbol,
                            "Company": stock["company"] or symbol,
                            "Fib Level": f"{signal['fib_ratio']:.3f}",
                            "Fib Price (₹)": round(float(signal["fib_price"]), 2),
                            "Signal Time": signal_candle["timestamp"].strftime("%H:%M"),
                            "Signal Close (₹)": round(entry, 2),
                            "Later High (₹)": round(later_high, 2),
                            "Max Growth (%)": round(max_growth, 2),
                            "Max Drawdown (%)": round(max_drawdown, 2),
                            "End Close (₹)": round(final_close, 2),
                            "End Return (%)": round(close_return, 2),
                            "Growth Target Hit": max_growth >= float(growth_target),
                            "Later Candles": len(later),
                        })
            except Exception as exc:
                errors.append(f"{trade_day.isoformat()} {symbol}: {exc}")
            progress.progress(index / max(len(work), 1), text=f"Backtest progress: {index}/{len(work)} stocks")
        progress.empty()
        status.empty()
        st.session_state["fib_backtest_results"] = results
        st.session_state["fib_backtest_errors"] = errors
        st.session_state["fib_backtest_checked"] = checked
        st.session_state["fib_backtest_target"] = float(growth_target)
        st.session_state["fib_backtest_work_count"] = len(work)

results = st.session_state.get("fib_backtest_results")
if results is not None:
    frame = pd.DataFrame(results)
    errors = st.session_state.get("fib_backtest_errors", [])
    checked = st.session_state.get("fib_backtest_checked", 0)
    tested = st.session_state.get("fib_backtest_work_count", 0)
    target = st.session_state.get("fib_backtest_target", growth_target)

    st.divider()
    st.subheader("Backtest results")
    st.caption(f"Successfully checked {checked}/{tested} stock-days · Growth target: {target:.1f}%")
    if errors:
        with st.expander(f"Data/errors ({len(errors)})"):
            for error in errors[:100]:
                st.write("• " + error)

    if frame.empty:
        st.warning(
            "No Fibonacci sweep-and-reclaim signals were found with later candles available. "
            "This does not mean the stocks never touched a level; the rule requires a wick below "
            "the level and a candle close back above it."
        )
    else:
        signal_count = len(frame)
        target_hits = int(frame["Growth Target Hit"].sum())
        hit_rate = target_hits / signal_count * 100
        average_growth = frame["Max Growth (%)"].mean()
        average_close_return = frame["End Return (%)"].mean()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Signals", f"{signal_count:,}")
        m2.metric(f"Growth target hit (≥{target:.1f}%)", f"{hit_rate:.1f}%", f"{target_hits}/{signal_count}")
        m3.metric("Average max growth", f"{average_growth:.2f}%")
        m4.metric("Average end-of-day return", f"{average_close_return:.2f}%")

        summary = (
            frame.groupby("Fib Level", as_index=False)
            .agg(
                Signals=("Symbol", "count"),
                Target_Hits=("Growth Target Hit", "sum"),
                Avg_Max_Growth=("Max Growth (%)", "mean"),
                Avg_End_Return=("End Return (%)", "mean"),
            )
        )
        summary["Hit Rate (%)"] = summary["Target_Hits"] / summary["Signals"] * 100
        summary = summary.rename(columns={
            "Target_Hits": "Target hits",
            "Avg_Max_Growth": "Avg max growth (%)",
            "Avg_End_Return": "Avg end return (%)",
        })
        st.markdown("#### Performance by Fibonacci level")
        st.dataframe(summary.round(2), use_container_width=True, hide_index=True)
        chart = px.bar(
            summary,
            x="Fib Level",
            y="Hit Rate (%)",
            text="Hit Rate (%)",
            title=f"Growth target hit rate by Fibonacci level (target {target:.1f}%)",
        )
        chart.update_layout(
            template="plotly_dark",
            paper_bgcolor="#0b1120",
            plot_bgcolor="#0f172a",
            yaxis_range=[0, 100],
            height=380,
            margin={"l": 20, "r": 20, "t": 55, "b": 25},
        )
        st.plotly_chart(chart, use_container_width=True)
        st.markdown("#### Individual signals")
        st.dataframe(
            frame.sort_values(["Date", "Symbol", "Signal Time"]),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "⬇️ Download backtest results CSV",
            frame.to_csv(index=False).encode("utf-8"),
            "fibonacci_backtest_results.csv",
            "text/csv",
            use_container_width=True,
        )

st.caption(
    "Important: the tested universe is limited to stocks already saved in your opening-momentum watchlists. "
    "The backtest uses same-day 15-minute follow-through only, assumes entry at the sweep candle close, "
    "does not include brokerage, taxes, slippage, or execution delay, and does not prove profitability."
)
