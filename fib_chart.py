from io import BytesIO

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from fib_strategy import calculate_fib_levels

LEVEL_COLORS = {
    0.50: "#22c55e",
    0.618: "#06b6d4",
    0.786: "#f59e0b",
}

def create_fib_chart(symbol, company, candles, impulse_low, impulse_high, signal):
    rows = candles[-24:]
    if not rows:
        raise ValueError("No candles available to draw the Fibonacci chart.")
    levels = calculate_fib_levels(impulse_low, impulse_high)
    figure, axis = plt.subplots(figsize=(11, 6), dpi=170)
    figure.patch.set_facecolor("#0b1120")
    axis.set_facecolor("#0b1120")

    for index, candle in enumerate(rows):
        bullish = candle["close"] >= candle["open"]
        candle_color = "#19c37d" if bullish else "#ef4444"
        axis.vlines(index, candle["low"], candle["high"], color=candle_color, linewidth=1.2, zorder=2)
        body_low = min(candle["open"], candle["close"])
        body_height = max(abs(candle["close"] - candle["open"]), max(candle["high"] - candle["low"], 0.01) * 0.025)
        axis.add_patch(Rectangle(
            (index - 0.29, body_low), 0.58, body_height,
            facecolor=candle_color, edgecolor=candle_color, linewidth=0.8, zorder=3
        ))

    for ratio, price in levels.items():
        color = LEVEL_COLORS[ratio]
        width = 2.2 if ratio == signal["fib_ratio"] else 1.25
        axis.axhline(price, color=color, linewidth=width, linestyle="-", alpha=0.95)
        axis.text(
            1.005, price, f"  {ratio:.3f}  {price:.2f}",
            color=color, fontsize=9, va="center",
            transform=axis.get_yaxis_transform()
        )

    axis.axhline(impulse_high, color="#94a3b8", linewidth=0.9, linestyle="--", alpha=0.7)
    axis.axhline(impulse_low, color="#94a3b8", linewidth=0.9, linestyle="--", alpha=0.7)
    signal_index = len(rows) - 1
    axis.scatter(
        [signal_index], [signal["candle_low"]],
        marker="v", s=75, color="#f8fafc", edgecolors="#0b1120", zorder=5
    )
    axis.set_title(
        f"{symbol} · {company} | 15m Fibonacci sweep & reclaim",
        color="#f8fafc", fontsize=13, loc="left", pad=15
    )
    axis.set_ylabel("Price (₹)", color="#cbd5e1")
    axis.tick_params(axis="y", colors="#cbd5e1")
    axis.set_xticks(range(len(rows)))
    axis.set_xticklabels(
        [candle["timestamp"].strftime("%H:%M") for candle in rows],
        rotation=45, ha="right", fontsize=8, color="#94a3b8"
    )
    axis.grid(axis="y", color="#334155", alpha=0.35, linewidth=0.6)
    for spine in axis.spines.values():
        spine.set_color("#334155")
    axis.margins(x=0.04)
    figure.tight_layout()

    buffer = BytesIO()
    figure.savefig(buffer, format="png", facecolor=figure.get_facecolor(), bbox_inches="tight")
    plt.close(figure)
    buffer.seek(0)
    return buffer.getvalue()
