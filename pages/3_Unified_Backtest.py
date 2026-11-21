from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import get_historical_15m_candles, get_historical_15m_dates, get_historical_15m_symbols
from fib_strategy import FIB_LEVELS, calculate_fib_levels, backtest_fib_reversal_sequences
from opening_range_strategy import backtest_opening_range_buy
from telegram_alerts import send_backtest_report

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="Unified Strategy Backtest", page_icon="🧪", layout="wide")
st.title("🧪 Unified Historical Backtest")
st.caption(
    "Select one trading day. The app tests every stock with archived 15-minute candles against Strategy 1 "
    "(Opening-Range Breakout) and Strategy 2 (Fibonacci Reversal), then sends a Telegram report when matches exist."
)

with st.expander("Strategy rules", expanded=False):
    st.markdown(
        """
        **Strategy 1 — Opening-range breakout**
        - 09:15 candle closes bullish.
        - 09:30 candle closes inside candle 1's range and has a lower wick.
        - 09:45 candle trades above candle 2 high.

        **Strategy 2 — Fibonacci reversal**
        - Calculate 0.50, 0.618 and 0.786 from the 09:15 candle.
        - Candle A does not sweep/reclaim a watched level.
        - Candle B sweeps below a Fib level and closes back above it.
        - Candle C closes above candle A high.
        - Candle D closes bullish above candle C close.
        """
    )

archive_dates = [date.fromisoformat(value) for value in get_historical_15m_dates()]
archive_symbols = get_historical_15m_symbols()

c1, c2, c3 = st.columns(3)
with c1:
    selected_day = st.date_input(
        "Trading day",
        value=archive_dates[-1] if archive_dates else datetime.now(IST).date(),
        help="Choose one historical session. Only candles from this date are used.",
    )
with c2:
    st.metric("Archived stocks", f"{len(archive_symbols):,}")
with c3:
    st.metric("Archived trading days", f"{len(archive_dates):,}")

day_symbols = []
if selected_day.isoformat() in set(get_historical_15m_dates()):
    day_symbols = [
        symbol for symbol in archive_symbols
        if get_historical_15m_candles(symbol, selected_day)
    ]

st.caption(
    f"Selected day: {selected_day:%d %b %Y} · "
    f"Stocks with archived candles: {len(day_symbols):,}"
)

if not archive_dates:
    st.warning(
        "Your SQLite archive has no historical 15-minute dates yet. Download historical 15-minute candles "
        "from the Angel One archive downloader before running this backtest."
    )

run = st.button(
    "▶ Run both strategies for this day",
    type="primary",
    use_container_width=True,
    disabled=not day_symbols,
)

if run:
    rows = []
    errors = []
    progress = st.progress(0, text="Preparing selected-day backtest...")
    for index, symbol in enumerate(day_symbols, start=1):
        try:
            candles = get_historical_15m_candles(symbol, selected_day)
            candles = [
                candle for candle in candles
                if time(9, 15) <= candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) < time(15, 30)
            ]
            if not candles:
                progress.progress(index / len(day_symbols), text=f"{symbol}: no candles")
                continue

            opening_result = backtest_opening_range_buy(candles, 2.0)
            if opening_result:
                rows.append({
                    "date": selected_day.isoformat(),
                    "symbol": symbol,
                    "strategy": "Strategy 1 · Opening Range",
                    "signal_time": opening_result["breakout_candle_time"].strftime("%H:%M"),
                    "fib_level": "—",
                    "entry": opening_result["entry_price"],
                    "stop": opening_result["stop_price"],
                    "target": opening_result["target_price"],
                    "exit": opening_result["exit_price"],
                    "exit_time": opening_result["exit_time"].strftime("%H:%M"),
                    "outcome": opening_result["outcome"],
                    "return_pct": opening_result["return_pct"],
                    "realized_r": opening_result["realized_r"],
                })

            first_candle = next(
                (candle for candle in candles
                 if candle["timestamp"].astimezone(IST).time().replace(tzinfo=None) == time(9, 15)),
                None,
            )
            if first_candle:
                fib_levels = calculate_fib_levels(first_candle["low"], first_candle["high"])
                fib_results = backtest_fib_reversal_sequences(candles, fib_levels, 1.0)
                if fib_results:
                    fib_result = fib_results[0]
                    rows.append({
                        "date": selected_day.isoformat(),
                        "symbol": symbol,
                        "strategy": "Strategy 2 · Fibonacci Reversal",
                        "signal_time": fib_result["candle_time"].strftime("%H:%M"),
                        "fib_level": f"{fib_result['fib_ratio']:.3f} · ₹{fib_result['fib_price']:.2f}",
                        "entry": fib_result["entry_price"],
                        "stop": fib_result["stop_price"],
                        "target": fib_result["target_price"],
                        "exit": fib_result["exit_price"],
                        "exit_time": fib_result["exit_time"].strftime("%H:%M"),
                        "outcome": fib_result["outcome"],
                        "return_pct": fib_result["return_pct"],
                        "realized_r": (
                            (fib_result["exit_price"] - fib_result["entry_price"])
                            / (fib_result["entry_price"] - fib_result["stop_price"])
                            if fib_result["entry_price"] > fib_result["stop_price"] else 0.0
                        ),
                    })
        except Exception as exc:
            errors.append(f"{symbol}: {str(exc)[:180]}")
        progress.progress(index / len(day_symbols), text=f"Testing {symbol} · {index:,}/{len(day_symbols):,}")

    result_frame = pd.DataFrame(rows)
    st.session_state["unified_backtest_results"] = result_frame
    st.session_state["unified_backtest_day"] = selected_day.isoformat()
    st.session_state["unified_backtest_scanned"] = len(day_symbols)
    st.session_state["unified_backtest_errors"] = errors
    st.session_state["unified_backtest_telegram_sent"] = False

    if not result_frame.empty:
        report_items = []
        for _, item in result_frame.iterrows():
            report_items.append({
                "symbol": item["symbol"],
                "strategy": item["strategy"],
                "entry": item["entry"],
                "stop": item["stop"],
                "exit": item["exit"],
                "outcome": item["outcome"],
                "return_pct": item["return_pct"],
            })
        try:
            send_backtest_report(
                selected_day.isoformat(), report_items, len(day_symbols), 0, errors
            )
            st.session_state["unified_backtest_telegram_sent"] = True
            st.success(f"Telegram report sent for {len(result_frame)} strategy matches.")
        except Exception as exc:
            st.error(f"Backtest completed, but Telegram delivery failed: {exc}")
    else:
        st.info("No stocks matched either strategy on the selected date. No Telegram message was sent.")

frame = st.session_state.get("unified_backtest_results")
if frame is not None and st.session_state.get("unified_backtest_day") == selected_day.isoformat():
    st.markdown("### Selected-day results")
    if frame.empty:
        st.warning("No qualifying matches found.")
    else:
        total = len(frame)
        winners = int((frame["realized_r"] > 0).sum())
        average_return = float(frame["return_pct"].mean())
        net_r = float(frame["realized_r"].sum())
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Matching setups", f"{total:,}")
        m2.metric("Positive outcomes", f"{winners:,}")
        m3.metric("Average return", f"{average_return:.2f}%")
        m4.metric("Net R", f"{net_r:.2f}R")

        st.dataframe(
            frame.sort_values(["strategy", "symbol"]),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "⬇️ Download selected-day results CSV",
            frame.to_csv(index=False).encode("utf-8"),
            f"strategy_backtest_{selected_day.isoformat()}.csv",
            "text/csv",
        )

    if st.session_state.get("unified_backtest_telegram_sent"):
        st.caption("Telegram report was sent for this run.")
    errors = st.session_state.get("unified_backtest_errors", [])
    if errors:
        with st.expander(f"Symbol errors ({len(errors)})"):
            for error in errors:
                st.write("• " + error)

st.warning(
    "Research limitations: this test uses archived 15-minute OHLC candles only. When stop and target are both "
    "inside the same candle, stop is assumed first. Results exclude brokerage, taxes, spread, slippage, partial "
    "fills and intrabar sequencing. Historical matches are not live trading recommendations."
)
