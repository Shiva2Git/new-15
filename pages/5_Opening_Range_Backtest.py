from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from database import (
    get_historical_15m_candles,
    get_historical_15m_dates,
    get_historical_15m_symbols,
)
from opening_range_strategy import backtest_opening_range_buy

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="Opening Range Backtest", page_icon="🧪", layout="wide")
st.title("🧪 Strategy 1 · Opening Range Backtest")
st.caption(
    "Tests the exact first-two-15-minute-candle setup and third-candle breakout rule. "
    "Historical data comes only from the local SQLite archive; this page does not call Angel One."
)

st.info(
    "Rules: 09:15 candle bullish; 09:30 candle closes inside candle 1's range and has a lower wick; "
    "a 09:45 candle trades above candle 2 high. Entry reference is candle 2 high; stop reference is candle 2 low."
)

dates = [date.fromisoformat(value) for value in get_historical_15m_dates()]
symbols = get_historical_15m_symbols()

if not dates or not symbols:
    st.warning("No archived 15-minute candles found. Open the Fibonacci Backtest page and download historical 15-minute data first.")
    st.stop()

left, middle, right = st.columns(3)
with left:
    chosen_symbols = st.multiselect(
        "Stocks to test",
        options=symbols,
        default=symbols[:min(20, len(symbols))],
        help="Select the archived symbols you want to test.",
    )
with middle:
    date_range = st.date_input(
        "Trading date range",
        value=(max(min(dates), max(dates) - timedelta(days=29)), max(dates)),
        min_value=min(dates),
        max_value=max(dates),
    )
with right:
    reward_multiple = st.number_input(
        "Reward multiple (R)",
        min_value=0.5,
        max_value=10.0,
        value=2.0,
        step=0.5,
    )

if not isinstance(date_range, (tuple, list)) or len(date_range) != 2:
    st.warning("Select both a start and end date.")
    st.stop()

start_date, end_date = date_range
if start_date > end_date:
    st.error("Start date must be on or before end date.")
    st.stop()

eligible_dates = [day for day in dates if start_date <= day <= end_date]
st.caption(
    f"Archive: {len(symbols)} symbols · {len(dates)} dates · "
    f"Selected: {len(chosen_symbols)} symbols · {len(eligible_dates)} trading dates"
)

if st.button("▶ Run Opening Range Backtest", type="primary", use_container_width=True, disabled=not chosen_symbols or not eligible_dates):
    results = []
    progress = st.progress(0, text="Preparing historical test...")
    total = len(chosen_symbols) * len(eligible_dates)
    processed = 0

    for symbol in chosen_symbols:
        for day in eligible_dates:
            candles = get_historical_15m_candles(symbol, day)
            if candles:
                result = backtest_opening_range_buy(candles, reward_multiple)
                if result:
                    results.append({
                        "date": day.isoformat(),
                        "symbol": symbol,
                        "first_candle_close": result["first_close"],
                        "second_candle_high": result["range_high"],
                        "second_candle_low": result["range_low"],
                        "lower_wick": result["sell_side_wick"],
                        "breakout_time": result["breakout_candle_time"].strftime("%H:%M"),
                        "entry": result["entry_price"],
                        "stop": result["stop_price"],
                        "target": result["target_price"],
                        "exit_time": result["exit_time"].strftime("%H:%M"),
                        "exit": result["exit_price"],
                        "outcome": result["outcome"],
                        "return_pct": result["return_pct"],
                        "realized_r": result["realized_r"],
                        "bars_to_exit": result["bars_to_exit"],
                    })
            processed += 1
            progress.progress(
                processed / max(total, 1),
                text=f"Testing {symbol} · {day.isoformat()} · {processed:,}/{total:,}",
            )

    frame = pd.DataFrame(results)
    st.session_state["opening_range_backtest_results"] = frame
    st.session_state["opening_range_backtest_settings"] = {
        "symbols": chosen_symbols,
        "start": start_date.isoformat(),
        "end": end_date.isoformat(),
        "reward_multiple": reward_multiple,
    }

frame = st.session_state.get("opening_range_backtest_results")
if frame is not None:
    settings = st.session_state.get("opening_range_backtest_settings", {})
    st.markdown("### Results")
    if frame.empty:
        st.warning("No qualifying opening-range breakout trades were found in the selected archived data.")
    else:
        trades = len(frame)
        wins = int((frame["realized_r"] > 0).sum())
        losses = int((frame["realized_r"] < 0).sum())
        win_rate = wins / trades * 100
        total_r = float(frame["realized_r"].sum())
        average_r = float(frame["realized_r"].mean())
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Trades", f"{trades:,}")
        c2.metric("Win rate", f"{win_rate:.1f}%")
        c3.metric("Wins / losses", f"{wins} / {losses}")
        c4.metric("Net R", f"{total_r:.2f}R")
        c5.metric("Average R", f"{average_r:.2f}R")

        st.caption(
            f"Test settings: {settings.get('start')} to {settings.get('end')} · "
            f"{settings.get('reward_multiple')}R target · {len(settings.get('symbols', []))} symbols."
        )
        st.dataframe(frame, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Download backtest CSV",
            frame.to_csv(index=False).encode("utf-8"),
            "opening_range_backtest.csv",
            "text/csv",
        )

st.warning(
    "Limitations: the archive stores 15-minute candles, so if the third candle touches both stop and target, "
    "the test assumes stop first. This backtest does not include brokerage, taxes, slippage, spread, partial fills, "
    "or intrabar price sequence. Results are research only and do not establish a profitable edge."
)
