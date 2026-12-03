from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator

from fib_strategy import calculate_fib_levels

LEVEL_COLORS = {0.50: "#22c55e", 0.618: "#06b6d4", 0.786: "#f59e0b"}


def create_fib_chart(symbol, company, candles, impulse_low, impulse_high, signal):
    rows = candles[-24:]
    if not rows:
        raise ValueError("No candles available to draw the Fibonacci chart.")

    levels = calculate_fib_levels(impulse_low, impulse_high)
    figure, (axis, volume_axis) = plt.subplots(
        2, 1, figsize=(18, 11), dpi=220, sharex=True,
        gridspec_kw={"height_ratios": [4.4, 1], "hspace": 0.055}
    )
    figure.patch.set_facecolor("#0b1120")
    axis.set_facecolor("#0b1120")
    volume_axis.set_facecolor("#0b1120")

    signal_index = len(rows) - 1
    sweep_index = next((i for i, candle in enumerate(rows) if candle["timestamp"] == signal.get("sweep_time")), None)
    for index, candle in enumerate(rows):
        bullish = candle["close"] >= candle["open"]
        candle_color = "#16c784" if bullish else "#ea3943"
        axis.vlines(index, candle["low"], candle["high"], color=candle_color, linewidth=2.0, zorder=3)
        body_low = min(candle["open"], candle["close"])
        body_height = max(abs(candle["close"] - candle["open"]), max(candle["high"] - candle["low"], 0.01) * 0.035)
        axis.add_patch(Rectangle(
            (index - 0.37, body_low), 0.74, body_height,
            facecolor=candle_color, edgecolor=candle_color, linewidth=1.1, zorder=4
        ))
        volume_axis.bar(index, candle.get("volume", 0), width=0.74, color=candle_color, alpha=0.82, zorder=2)

    for ratio, price in levels.items():
        color = LEVEL_COLORS[ratio]
        active = ratio == signal["fib_ratio"]
        axis.axhline(
            price, color=color, linewidth=3.2 if active else 2.0,
            linestyle="-" if active else "--", alpha=1 if active else 0.88, zorder=1
        )
        axis.text(
            1.018, price, f"{ratio:.3f}  |  ₹{price:.2f}",
            color=color, fontsize=13, fontweight="bold" if active else "medium",
            va="center", transform=axis.get_yaxis_transform(),
            bbox={"facecolor": "#0b1120", "edgecolor": color if active else "#334155",
                  "boxstyle": "round,pad=0.42", "alpha": 0.98}
        )

    axis.axhline(impulse_high, color="#94a3b8", linewidth=1.4, linestyle=":", alpha=0.9)
    axis.axhline(impulse_low, color="#94a3b8", linewidth=1.4, linestyle=":", alpha=0.9)
    if signal.get("structure_break_level") is not None:
        level = signal["structure_break_level"]
        axis.axhline(level, color="#a78bfa", linewidth=2.0, linestyle="-.", alpha=0.95)
        axis.text(0.02, level, f"MSS BREAK  |  ₹{level:.2f}", color="#c4b5fd", fontsize=10, va="bottom", transform=axis.get_yaxis_transform(), bbox={"facecolor": "#1e1b4b", "edgecolor": "#7c3aed", "boxstyle": "round,pad=0.3"})
    axis.axvspan(signal_index - 0.48, signal_index + 0.48, color="#16c784", alpha=0.12, zorder=0)
    axis.scatter(
        [signal_index], [signal["candle_close"]], marker="^", s=220,
        color="#16c784", edgecolors="#0b1120", linewidths=1.5, zorder=7
    )
    axis.annotate(
        "BUY CONFIRM",
        xy=(signal_index, signal["candle_close"]),
        xytext=(max(0, signal_index - 5), signal["candle_close"]),
        color="#bbf7d0", fontsize=12, fontweight="bold",
        arrowprops={"arrowstyle": "->", "color": "#16c784", "lw": 1.8},
        bbox={"boxstyle": "round,pad=0.45", "facecolor": "#064e3b", "edgecolor": "#16c784"}
    )
    if sweep_index is not None:
        axis.axvspan(sweep_index - 0.48, sweep_index + 0.48, color="#f59e0b", alpha=0.12, zorder=0)
        axis.scatter(
            [sweep_index], [signal["sweep_low"]], marker="v", s=190,
            color="#f59e0b", edgecolors="#0b1120", linewidths=1.5, zorder=6
        )
        axis.annotate(
            "LIQUIDITY SWEEP",
            xy=(sweep_index, signal["sweep_low"]),
            xytext=(max(0, sweep_index - 5), signal["sweep_low"]),
            color="#fde68a", fontsize=11, fontweight="bold",
            arrowprops={"arrowstyle": "->", "color": "#f59e0b", "lw": 1.6},
            bbox={"boxstyle": "round,pad=0.45", "facecolor": "#451a03", "edgecolor": "#f59e0b"}
        )

    axis.set_title(
        f"{symbol}  |  {company}  |  15-MINUTE FIB SWEEP + REVERSAL",
        color="#f8fafc", fontsize=20, fontweight="bold", loc="left", pad=22
    )
    axis.set_ylabel("PRICE (₹)", color="#cbd5e1", fontsize=13, labelpad=12)
    axis.tick_params(axis="y", colors="#e2e8f0", labelsize=12, pad=8)
    axis.yaxis.tick_right()
    axis.yaxis.set_label_position("right")
    axis.grid(axis="y", color="#475569", alpha=0.42, linewidth=0.9)
    axis.set_xlim(-0.9, len(rows) + 3.5)
    axis.margins(y=0.16)

    volume_axis.set_ylabel("VOLUME", color="#94a3b8", fontsize=11, labelpad=10)
    volume_axis.tick_params(axis="y", colors="#94a3b8", labelsize=10)
    volume_axis.yaxis.tick_right()
    volume_axis.grid(axis="y", color="#334155", alpha=0.32, linewidth=0.7)
    volume_axis.xaxis.set_major_locator(MaxNLocator(8, integer=True))
    ticks = volume_axis.get_xticks()
    valid_ticks = [int(tick) for tick in ticks if 0 <= int(tick) < len(rows)]
    volume_axis.set_xticks(valid_ticks)
    volume_axis.set_xticklabels(
        [rows[index]["timestamp"].strftime("%H:%M") for index in valid_ticks],
        rotation=0, ha="center", fontsize=11, color="#cbd5e1"
    )
    volume_axis.set_xlabel("TIME (IST)", color="#cbd5e1", fontsize=12, labelpad=10)

    for current_axis in (axis, volume_axis):
        for spine in current_axis.spines.values():
            spine.set_color("#334155")
            spine.set_linewidth(1.0)
    figure.subplots_adjust(left=0.045, right=0.79, top=0.91, bottom=0.105)

    buffer = BytesIO()
    figure.savefig(buffer, format="png", facecolor=figure.get_facecolor(), bbox_inches="tight", pad_inches=0.2)
    plt.close(figure)
    buffer.seek(0)
    return buffer.getvalue()

def create_telegram_test_chart():
    timezone = ZoneInfo("Asia/Kolkata")
    end_time = datetime.now(timezone).replace(second=0, microsecond=0)
    closes = [111.2, 110.6, 109.8, 110.4, 109.3, 108.7, 109.1, 108.6]
    candles = []
    for index, close in enumerate(closes):
        open_price = close + (0.45 if index % 2 == 0 else -0.35)
        high = max(open_price, close) + 0.65
        low = min(open_price, close) - 0.55
        if index == len(closes) - 1:
            low = 106.9
            close = 108.5
            open_price = 109.0
            high = 110.0
        candles.append({
            "timestamp": end_time - timedelta(minutes=15 * (len(closes) - 1 - index)),
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": 10000 + index * 1250,
        })
    signal = {
        "fib_ratio": 0.618,
        "fib_price": 107.64,
        "candle_low": 106.9,
        "candle_close": 108.5,
    }
    return create_fib_chart(
        "TELEGRAM TEST",
        "Sample chart · not live market data",
        candles,
        100.0,
        120.0,
        signal,
    )

