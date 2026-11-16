from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

from angelone_provider import get_15m_candles, get_historical_candles, get_nse_eq_token_map
from constant import angelone_configured
from database import (
    get_available_dates, get_watchlist, save_historical_15m_candles,
    get_historical_15m_candles, get_historical_15m_stats,
    get_historical_15m_dates, get_historical_15m_symbols, get_all_watchlist_symbols,
    get_historical_download_job, start_historical_download_job,
    update_historical_download_job,
)
from fib_strategy import FIB_LEVELS, detect_bullish_sweeps, normalize_candle_rows
from stock_chart import build_stock_chart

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


st.markdown("### 📥 Six-month historical data")
st.caption("One click starts the automatic EQ-universe download from nifty500.csv. No manual stock selection is required. Progress is saved in SQLite and each run processes a safe batch so you can resume after a Streamlit Cloud restart.")

csv_path = Path(__file__).resolve().parents[1] / "nifty500.csv"
universe = []
csv_problem = None
try:
    universe_frame = pd.read_csv(csv_path)
    required_columns = {"SYMBOL", " SERIES"}
    if not required_columns.issubset(set(universe_frame.columns)):
        raise ValueError("nifty500.csv must contain SYMBOL and SERIES columns.")
    universe = sorted(set(
        str(symbol).strip().upper()
        for symbol, series in zip(universe_frame["SYMBOL"], universe_frame[" SERIES"])
        if pd.notna(symbol) and str(series).strip().upper() == "EQ"
    ))
except Exception as exc:
    csv_problem = str(exc)

if csv_problem:
    st.error(f"Could not read nifty500.csv: {csv_problem}")
else:
    st.caption(f"CSV universe loaded: {len(universe):,} EQ symbols. The repository file currently contains more than 500 EQ listings.")

job = get_historical_download_job()
if job and job.get("status") == "running" and job.get("symbols") != universe:
    st.warning("The saved download job uses an older stock list. Starting a new job will reset its progress counters, but already downloaded candles remain safely stored.")

action_col, info_col = st.columns([1, 2])
with action_col:
    start_download = st.button("⬇️ Start / Restart full EQ download", type="primary", use_container_width=True, disabled=not universe)
    resume_download = st.button("▶ Resume next batch", use_container_width=True, disabled=not job or job.get("status") == "completed")
with info_col:
    st.caption("Data source: Angel One SmartAPI · 15-minute candles · 183 calendar days · saved to SQLite.")
    st.caption("Each run handles up to 10 stocks (about 100 date-batch requests). Continue with Resume until all symbols finish.")

if start_download:
    if not angelone_configured():
        st.error("Configure Angel One SmartAPI credentials in Streamlit Secrets first.")
    elif not universe:
        st.error("No EQ symbols were loaded from nifty500.csv.")
    else:
        end_day = datetime.now(IST).date()
        start_day = end_day - timedelta(days=183)
        start_historical_download_job(universe, start_day.isoformat(), end_day.isoformat())
        st.success(f"Started a new six-month download for {len(universe):,} EQ symbols. Existing archive candles are preserved.")
        st.rerun()

job = get_historical_download_job()
if resume_download and job:
    if not angelone_configured():
        st.error("Configure Angel One SmartAPI credentials in Streamlit Secrets first.")
    elif job.get("status") == "completed":
        st.success("All symbols in this download job are complete.")
    else:
        symbols = job["symbols"]
        next_index = int(job["next_symbol_index"])
        batch_size = 10
        batch_symbols = symbols[next_index:next_index + batch_size]
        start_day = date.fromisoformat(job["start_date"])
        end_day = date.fromisoformat(job["end_date"])
        total_chunks_per_symbol = ((end_day - start_day).days // 20) + 1
        total_chunks = len(symbols) * total_chunks_per_symbol
        completed_chunks = int(job["completed_chunks"])
        failed_chunks = int(job["failed_chunks"])
        total_saved = int(job["total_saved"])
        errors = list(job["errors"])
        run_chunks = len(batch_symbols) * total_chunks_per_symbol
        progress = st.progress(
            min(completed_chunks / max(total_chunks, 1), 1.0),
            text=f"Overall: {completed_chunks:,}/{total_chunks:,} date batches"
        )
        task_status = st.empty()
        metrics = st.columns(4)
        saved_metric, done_metric, issue_metric, stock_metric = [x.empty() for x in metrics]
        saved_metric.metric("Candles saved", f"{total_saved:,}")
        done_metric.metric("Date batches", f"{completed_chunks:,}/{total_chunks:,}")
        issue_metric.metric("Issues", f"{failed_chunks:,}")
        stock_metric.metric("Stocks completed", f"{next_index:,}/{len(symbols):,}")
        try:
            token_map = get_nse_eq_token_map(batch_symbols)
        except Exception as exc:
            st.error(f"Could not load Angel One instrument master: {exc}")
            token_map = {}

        processed_symbols = 0
        for symbol in batch_symbols:
            token = token_map.get(symbol)
            if not token:
                errors.append(f"{symbol}: Angel One instrument token not found")
                failed_chunks += total_chunks_per_symbol
                completed_chunks += total_chunks_per_symbol
                processed_symbols += 1
                update_historical_download_job(next_index + processed_symbols, total_saved, completed_chunks, failed_chunks, errors)
                progress.progress(min(completed_chunks / max(total_chunks, 1), 1.0), text=f"Overall: {completed_chunks:,}/{total_chunks:,} date batches")
                issue_metric.metric("Issues", f"{failed_chunks:,}")
                stock_metric.metric("Stocks completed", f"{next_index + processed_symbols:,}/{len(symbols):,}")
                continue

            task_status.info(f"**Stock {next_index + processed_symbols + 1:,}/{len(symbols):,}: {symbol}**")
            for chunk_index in range(total_chunks_per_symbol):
                chunk_start = start_day + timedelta(days=chunk_index * 20)
                chunk_end = min(chunk_start + timedelta(days=19), end_day)
                if chunk_start > end_day:
                    continue
                try:
                    task_status.info(
                        f"**Stock {next_index + processed_symbols + 1:,}/{len(symbols):,}: {symbol}**  ·  "
                        f"Date batch {chunk_index + 1}/{total_chunks_per_symbol}: {chunk_start:%d %b} – {chunk_end:%d %b %Y}"
                    )
                    raw = get_historical_candles(
                        symbol, token, "FIFTEEN_MINUTE",
                        f"{chunk_start.isoformat()} 09:15",
                        f"{chunk_end.isoformat()} 15:30",
                    )
                    rows = normalize_candle_rows(raw, IST)
                    rows = [
                        row for row in rows
                        if start_day <= row["timestamp"].date() <= end_day
                        and time(9, 15) <= row["timestamp"].time() < time(15, 30)
                    ]
                    total_saved += save_historical_15m_candles(symbol, rows, "Angel One SmartAPI")
                except Exception as exc:
                    failed_chunks += 1
                    errors.append(f"{symbol} {chunk_start}–{chunk_end}: {exc}")
                completed_chunks += 1
                fraction = min(completed_chunks / max(total_chunks, 1), 1.0)
                progress.progress(fraction, text=f"Overall: {fraction:.1%} · {completed_chunks:,}/{total_chunks:,} date batches")
                saved_metric.metric("Candles saved", f"{total_saved:,}")
                done_metric.metric("Date batches", f"{completed_chunks:,}/{total_chunks:,}")
                issue_metric.metric("Issues", f"{failed_chunks:,}")
            processed_symbols += 1
            update_historical_download_job(
                next_index + processed_symbols, total_saved, completed_chunks,
                failed_chunks, errors, "running"
            )
            stock_metric.metric("Stocks completed", f"{next_index + processed_symbols:,}/{len(symbols):,}")

        new_index = next_index + processed_symbols
        final_status = "completed" if new_index >= len(symbols) else "running"
        update_historical_download_job(
            new_index, total_saved, completed_chunks, failed_chunks, errors, final_status
        )
        if final_status == "completed":
            task_status.success("Full EQ universe download completed.")
        else:
            task_status.success(f"Batch completed. {new_index:,}/{len(symbols):,} stocks processed. Click Resume next batch to continue.")
        st.rerun()

job = get_historical_download_job()
if job:
    total_symbols = len(job.get("symbols", []))
    next_index = int(job.get("next_symbol_index", 0))
    total_chunks_per_symbol = ((date.fromisoformat(job["end_date"]) - date.fromisoformat(job["start_date"])).days // 20) + 1
    total_chunks = total_symbols * total_chunks_per_symbol
    complete_pct = min(int(job.get("completed_chunks", 0) / max(total_chunks, 1) * 100), 100)
    st.markdown("#### Download job dashboard")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Universe progress", f"{next_index:,}/{total_symbols:,}", f"{complete_pct}% batches")
    k2.metric("Candles archived", f"{int(job.get('total_saved', 0)):,}")
    k3.metric("Successful / attempted batches", f"{int(job.get('completed_chunks', 0)) - int(job.get('failed_chunks', 0)):,}/{int(job.get('completed_chunks', 0)):,}")
    k4.metric("Failed batches", f"{int(job.get('failed_chunks', 0)):,}")
    st.progress(complete_pct / 100, text=f"{complete_pct}% of historical download processed")
    if job.get("errors"):
        with st.expander(f"Download errors ({len(job['errors'])})"):
            for message in job["errors"][-100:]:
                st.write("• " + message)
    if job.get("status") == "completed":
        st.success("All EQ symbols have been processed. The local archive is ready for backtesting.")
    else:
        st.info("Download is resumable. Use Resume next batch to continue from the saved stock index.")

history_stats = get_historical_15m_stats()
st.caption(
    f"Local archive: {history_stats.get('candles', 0):,} candles · "
    f"{history_stats.get('symbols', 0)} symbols · "
    f"{history_stats.get('first_date') or '—'} to {history_stats.get('last_date') or '—'}"
)
selected_symbols = sorted(set(get_all_watchlist_symbols()) | set(get_historical_15m_symbols()))
if not selected_symbols:
    selected_symbols = universe


saved_dates = set(get_available_dates())
archive_dates = set(get_historical_15m_dates())
all_backtest_dates = sorted(saved_dates | archive_dates)
available_dates = [date.fromisoformat(value) for value in all_backtest_dates]
minimum_saved = min(available_dates) if available_dates else None
maximum_saved = max(available_dates) if available_dates else None
if available_dates:
    with st.container(border=True):
        st.subheader("Backtest settings")
        c1, c2 = st.columns(2)
        with c1:
            date_range = st.date_input(
                "Backtest date range",
                value=(max(minimum_saved, maximum_saved - timedelta(days=6)), maximum_saved),
                min_value=minimum_saved,
                max_value=maximum_saved,
                help="Dates are available from saved opening watchlists or downloaded 15-minute candle history.",
            )
        with c2:
            growth_target = st.number_input(
                "Growth target after recovery (%)",
                min_value=0.1,
                max_value=20.0,
                value=1.0,
                step=0.1,
                help="A target hit is measured from the recovery confirmation candle close.",
            )
        max_recovery_bars = st.number_input(
            "Maximum wait for recovery (15-minute candles)",
            min_value=1,
            max_value=24,
            value=8,
            step=1,
            help="Recovery must happen within this many completed candles after the sweep. 8 candles = 2 hours.",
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
            f"Trading dates in range: {len(eligible_dates)} · "
            f"Selected stocks are tested using saved watchlist opening candles or archived 09:15 candles."
        )

        provider_label = "SQLite archive → Angel One SmartAPI" if angelone_configured() else "SQLite archive only (Angel One not configured)"
        st.caption(f"Historical data source: {provider_label}")
        run = st.button("▶ Run Fibonacci Backtest", type="primary", use_container_width=True, disabled=not eligible_dates or not selected_symbols)

else:
    st.info("No saved dates yet. Download historical candles above; available backtest dates will appear here after the download.")
    run = False
    eligible_dates = []
    growth_target = 1.0
    max_recovery_bars = 8

def fetch_candles(symbol, trade_day, token=None):
    cached = get_historical_15m_candles(symbol, trade_day)
    if cached:
        return cached
    if angelone_configured():
        if not token:
            raise RuntimeError("Angel One NSE instrument token is missing.")
        end_time = datetime.combine(trade_day, time(15, 31), tzinfo=IST)
        raw = get_15m_candles(symbol, token, trade_day, end_time)
        rows = normalize_candle_rows(raw, IST)
        if rows:
            save_historical_15m_candles(symbol, rows)
        return rows
    raise RuntimeError(
        "No saved 15-minute candles for this date. Connect Angel One and use "
        "'Download last 6 months data' before running this backtest."
    )



if run:
    if not selected_symbols:
        st.warning("Select at least one stock.")
    else:
        work = []
        for day in eligible_dates:
            saved_rows = {
                row["symbol"]: row
                for row in get_watchlist(day.isoformat())
                if row["symbol"] in selected_symbols
            }
            for symbol in selected_symbols:
                stock = saved_rows.get(symbol)
                if stock is None:
                    candles_for_day = get_historical_15m_candles(symbol, day)
                    opening = next(
                        (item for item in candles_for_day if item["timestamp"].time() == time(9, 15)),
                        None,
                    )
                    if opening is None:
                        continue
                    stock = {
                        "symbol": symbol,
                        "company": symbol,
                        "high": float(opening["high"]),
                        "low": float(opening["low"]),
                    }
                work.append((day, stock))

        token_map = {}
        errors = []
        missing_history = [
            (day, row["symbol"])
            for day, row in work
            if not get_historical_15m_candles(row["symbol"], day)
        ]
        token_map = {}
        if missing_history and angelone_configured():
            try:
                token_map = get_nse_eq_token_map(sorted(set(symbol for _, symbol in missing_history)))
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
                        sweep_low = float(signal["candle_low"])
                        sweep_high = float(signal["candle_high"])
                        recovery = None
                        recovery_index = None
                        recovery_window = later[:int(max_recovery_bars)]
                        for offset, candidate in enumerate(recovery_window):
                            if float(candidate["close"]) < sweep_low:
                                break
                            if float(candidate["close"]) > sweep_high:
                                recovery = candidate
                                recovery_index = offset
                                break

                        base = {
                            "Date": trade_day.isoformat(),
                            "Symbol": symbol,
                            "Company": stock["company"] or symbol,
                            "Fib Level": f"{signal['fib_ratio']:.3f}",
                            "Fib Price (₹)": round(float(signal["fib_price"]), 2),
                            "Sweep Time": signal_candle["timestamp"].strftime("%H:%M"),
                            "Sweep Low (₹)": round(sweep_low, 2),
                            "Sweep High (₹)": round(sweep_high, 2),
                            "Sweep Close (₹)": round(float(signal["candle_close"]), 2),
                            "Recovery Found": recovery is not None,
                            "Recovery Time": recovery["timestamp"].strftime("%H:%M") if recovery else "",
                            "Minutes to Recovery": round((recovery["timestamp"] - signal_candle["timestamp"]).total_seconds() / 60, 1) if recovery else None,
                            "Recovery Entry (₹)": round(float(recovery["close"]), 2) if recovery else None,
                            "Recovery Wait Bars": recovery_index + 1 if recovery else None,
                        }

                        if recovery is None:
                            results.append({
                                **base,
                                "Recovery Status": "Invalidated" if any(float(x["close"]) < sweep_low for x in recovery_window) else "No recovery in window",
                                "Later High (₹)": None,
                                "Max Gain After Recovery (%)": None,
                                "Max Drawdown After Recovery (%)": None,
                                "End Close (₹)": None,
                                "End Return (%)": None,
                                "Growth Target Hit": False,
                                "Target Hit Time": "",
                                "Stop Hit": False,
                                "Outcome": "No recovery",
                                "Candles After Recovery": 0,
                            })
                            continue

                        entry = float(recovery["close"])
                        after_recovery = later[recovery_index + 1:]
                        tracking = after_recovery
                        if not tracking:
                            results.append({
                                **base,
                                "Recovery Status": "Confirmed",
                                "Later High (₹)": round(entry, 2),
                                "Max Gain After Recovery (%)": 0.0,
                                "Max Drawdown After Recovery (%)": 0.0,
                                "End Close (₹)": round(entry, 2),
                                "End Return (%)": 0.0,
                                "Growth Target Hit": False,
                                "Target Hit Time": "",
                                "Stop Hit": False,
                                "Outcome": "No candles after confirmation",
                                "Candles After Recovery": 0,
                            })
                            continue

                        later_high = max(float(x["high"]) for x in tracking)
                        later_low = min(float(x["low"]) for x in tracking)
                        final_close = float(tracking[-1]["close"])
                        max_growth = ((later_high - entry) / entry) * 100 if entry else 0.0
                        max_drawdown = ((later_low - entry) / entry) * 100 if entry else 0.0
                        close_return = ((final_close - entry) / entry) * 100 if entry else 0.0
                        target_price = entry * (1 + float(growth_target) / 100)
                        target_time = ""
                        stop_hit = False
                        outcome = "Target not reached"
                        for candle in tracking:
                            touched_stop = float(candle["low"]) <= sweep_low
                            touched_target = float(candle["high"]) >= target_price
                            if touched_stop and touched_target:
                                stop_hit = True
                                outcome = "Stop first (same-candle ambiguity)"
                                break
                            if touched_stop:
                                stop_hit = True
                                outcome = "Stop hit"
                                break
                            if touched_target:
                                target_time = candle["timestamp"].strftime("%H:%M")
                                outcome = "Target hit"
                                break
                        results.append({
                            **base,
                            "Recovery Status": "Confirmed",
                            "Later High (₹)": round(later_high, 2),
                            "Max Gain After Recovery (%)": round(max_growth, 2),
                            "Max Drawdown After Recovery (%)": round(max_drawdown, 2),
                            "End Close (₹)": round(final_close, 2),
                            "End Return (%)": round(close_return, 2),
                            "Growth Target Hit": outcome == "Target hit",
                            "Target Hit Time": target_time,
                            "Stop Hit": stop_hit,
                            "Outcome": outcome,
                            "Candles After Recovery": len(tracking),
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
        st.session_state["fib_backtest_recovery_bars"] = int(max_recovery_bars)
        st.session_state["fib_backtest_work_count"] = len(work)

results = st.session_state.get("fib_backtest_results")
if results is not None:
    frame = pd.DataFrame(results)
    errors = st.session_state.get("fib_backtest_errors", [])
    checked = st.session_state.get("fib_backtest_checked", 0)
    tested = st.session_state.get("fib_backtest_work_count", 0)
    target = st.session_state.get("fib_backtest_target", growth_target)
    recovery_bars = st.session_state.get("fib_backtest_recovery_bars", 8)

    st.divider()
    st.subheader("Backtest results")
    st.caption(f"Successfully checked {checked}/{tested} stock-days · Recovery window: {recovery_bars} candles ({recovery_bars * 15} minutes) · Growth target: {target:.1f}% after recovery")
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
        recovered = frame[frame["Recovery Found"] == True].copy()
        recovery_count = len(recovered)
        target_hits = int(recovered["Growth Target Hit"].sum()) if recovery_count else 0
        hit_rate = target_hits / recovery_count * 100 if recovery_count else 0.0
        average_growth = recovered["Max Gain After Recovery (%)"].dropna().mean() if recovery_count else 0.0
        average_close_return = recovered["End Return (%)"].dropna().mean() if recovery_count else 0.0
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Fib sweeps", f"{signal_count:,}")
        m2.metric("Recovered above sweep high", f"{recovery_count:,}", f"{recovery_count / signal_count * 100:.1f}%")
        m3.metric(f"Target hit after recovery (≥{target:.1f}%)", f"{hit_rate:.1f}%", f"{target_hits}/{recovery_count}")
        m4.metric("Average max gain after recovery", f"{average_growth:.2f}%")

        st.markdown("#### Performance by Fibonacci level")
        summary = (
            frame.groupby("Fib Level", as_index=False)
            .agg(
                Sweeps=("Symbol", "count"),
                Recoveries=("Recovery Found", "sum"),
                Target_Hits=("Growth Target Hit", "sum"),
                Avg_Recovery_Minutes=("Minutes to Recovery", "mean"),
                Avg_Max_Gain=("Max Gain After Recovery (%)", "mean"),
                Avg_End_Return=("End Return (%)", "mean"),
            )
        )
        summary["Recovery Rate (%)"] = summary["Recoveries"] / summary["Sweeps"] * 100
        summary["Target Hit Rate (%)"] = summary["Target_Hits"] / summary["Recoveries"].replace(0, pd.NA) * 100
        summary = summary.rename(columns={
            "Target_Hits": "Target hits",
            "Avg_Recovery_Minutes": "Avg minutes to recovery",
            "Avg_Max_Gain": "Avg max gain after recovery (%)",
            "Avg_End_Return": "Avg end return (%)",
        })
        st.dataframe(summary.round(2), use_container_width=True, hide_index=True)
        chart = px.bar(
            summary,
            x="Fib Level",
            y="Recovery Rate (%)",
            text="Recovery Rate (%)",
            title="How often each Fibonacci level recovers above the sweep candle high",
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

        st.markdown("#### 📈 Backtest analytics dashboard")
        analytics_left, analytics_right = st.columns(2)
        with analytics_left:
            outcome_frame = (
                frame.groupby("Outcome", as_index=False)
                .size()
                .rename(columns={"size": "Setups"})
                .sort_values("Setups", ascending=False)
            )
            outcome_chart = px.pie(
                outcome_frame, names="Outcome", values="Setups",
                hole=0.58, title="Setup outcome distribution",
            )
            outcome_chart.update_layout(
                template="plotly_dark", paper_bgcolor="#0b1120",
                plot_bgcolor="#0f172a", height=360,
                margin={"l": 10, "r": 10, "t": 55, "b": 10},
                legend={"orientation": "h", "y": -0.12},
            )
            with analytics_left:
                st.plotly_chart(outcome_chart, use_container_width=True)
        with analytics_right:
            daily = (
                recovered.groupby("Date", as_index=False)
                .agg(
                    Average_Return=("End Return (%)", "mean"),
                    Average_Max_Gain=("Max Gain After Recovery (%)", "mean"),
                    Setups=("Symbol", "count"),
                )
                .sort_values("Date")
            )
            daily_chart = px.line(
                daily, x="Date", y=["Average_Return", "Average_Max_Gain"],
                markers=True, title="Daily average return and maximum gain after recovery",
                labels={"value": "Return (%)", "variable": "Metric", "Date": "Trading date"},
            )
            daily_chart.update_layout(
                template="plotly_dark", paper_bgcolor="#0b1120",
                plot_bgcolor="#0f172a", height=360,
                margin={"l": 10, "r": 10, "t": 55, "b": 35},
                legend={"orientation": "h", "y": 1.12},
            )
            with analytics_right:
                st.plotly_chart(daily_chart, use_container_width=True)

        level_gain = (
            recovered.groupby("Fib Level", as_index=False)
            .agg(
                Average_Max_Gain=("Max Gain After Recovery (%)", "mean"),
                Average_End_Return=("End Return (%)", "mean"),
                Target_Hits=("Growth Target Hit", "sum"),
                Setups=("Symbol", "count"),
            )
        )
        level_gain["Target Hit Rate (%)"] = level_gain["Target_Hits"] / level_gain["Setups"] * 100
        level_chart = px.bar(
            level_gain, x="Fib Level",
            y=["Average_Max_Gain", "Average_End_Return"],
            barmode="group", title="Return profile by Fibonacci level",
            labels={"value": "Return (%)", "variable": "Metric"},
        )
        level_chart.update_layout(
            template="plotly_dark", paper_bgcolor="#0b1120",
            plot_bgcolor="#0f172a", height=380,
            margin={"l": 10, "r": 10, "t": 55, "b": 25},
            legend={"orientation": "h", "y": 1.12},
        )
        st.plotly_chart(level_chart, use_container_width=True)

        st.markdown("#### 📊 Selected setup chart")
        chart_options = frame.sort_values(["Date", "Symbol", "Sweep Time"]).reset_index(drop=True)
        chart_labels = [
            f"{row['Date']} · {row['Symbol']} · Fib {row['Fib Level']} · Sweep {row['Sweep Time']}"
            for _, row in chart_options.iterrows()
        ]
        selected_chart_index = st.selectbox(
            "Choose a backtest setup to inspect",
            options=range(len(chart_labels)),
            format_func=lambda index: chart_labels[index],
            key="fib_backtest_chart_selection",
        )
        chart_row = chart_options.iloc[int(selected_chart_index)]
        detail_cols = st.columns(4)
        detail_cols[0].metric("Selected stock", str(chart_row["Symbol"]))
        detail_cols[1].metric("Fib level", str(chart_row["Fib Level"]))
        detail_cols[2].metric("Sweep time", str(chart_row["Sweep Time"]))
        detail_cols[3].metric("Recovery", str(chart_row["Recovery Time"]) if chart_row.get("Recovery Time") else "Not recovered")
        chart_day = date.fromisoformat(str(chart_row["Date"]))
        chart_stock = next(
            (item for item in get_watchlist(chart_day.isoformat()) if item["symbol"] == chart_row["Symbol"]),
            None,
        )
        chart_candles = get_historical_15m_candles(chart_row["Symbol"], chart_day)
        if chart_candles and chart_stock is None:
            opening_chart_candle = next(
                (item for item in chart_candles if item["timestamp"].time() == time(9, 15)),
                None,
            )
            if opening_chart_candle:
                chart_stock = {
                    "low": float(opening_chart_candle["low"]),
                    "high": float(opening_chart_candle["high"]),
                }
        if chart_candles and chart_stock:
            chart_frame = pd.DataFrame(chart_candles)
            sweep_stamp = pd.Timestamp(chart_day.isoformat() + " " + str(chart_row["Sweep Time"])).tz_localize(IST)
            chart_frame["timestamp"] = pd.to_datetime(chart_frame["timestamp"])
            if chart_frame["timestamp"].dt.tz is None:
                chart_frame["timestamp"] = chart_frame["timestamp"].dt.tz_localize(IST)
            chart_frame = chart_frame[
                (chart_frame["timestamp"].dt.date == chart_day)
                & (chart_frame["timestamp"].dt.time >= time(9, 15))
            ]
            chart_figure = build_stock_chart(
                chart_frame,
                str(chart_row["Symbol"]),
                chart_day,
                float(chart_stock["low"]),
                float(chart_stock["high"]),
            )
            chart_figure.add_vline(
                x=sweep_stamp,
                line={"color": "#f59e0b", "width": 2, "dash": "dash"},
                annotation_text="FIB SWEEP",
                annotation_position="top",
            )
            if chart_row.get("Recovery Found") and chart_row.get("Recovery Time"):
                recovery_stamp = pd.Timestamp(chart_day.isoformat() + " " + str(chart_row["Recovery Time"])).tz_localize(IST)
                chart_figure.add_vline(
                    x=recovery_stamp,
                    line={"color": "#22c55e", "width": 2, "dash": "dot"},
                    annotation_text="RECOVERY",
                    annotation_position="top",
                )
            st.plotly_chart(
                chart_figure,
                use_container_width=True,
                config={
                    "scrollZoom": True,
                    "displaylogo": False,
                    "responsive": True,
                    "modeBarButtonsToRemove": ["select2d", "lasso2d"],
                    "modeBarButtonsToAdd": ["drawline", "drawrect", "eraseshape"],
                },
            )
        else:
            st.info("Chart candles are not in the local archive yet. Download the six-month history, then rerun the backtest.")
        st.markdown("#### Sweep and recovery timeline")
        st.dataframe(
            frame.sort_values(["Date", "Symbol", "Sweep Time"]),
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
    "Historical 15-minute candles are downloaded in 20-day Angel One chunks and persisted in SQLite. "
    "Recovery is the first later completed 15-minute candle that closes above the sweep candle high, "
    "within the selected wait window and before any close below the sweep low. Entry is the recovery candle close. "
    "The target/stop scan starts with the next candle; if one candle touches both target and stop, stop is counted first. "
    "This is a research simulation, not executed trades, and excludes brokerage, taxes, slippage and execution delay."
)
