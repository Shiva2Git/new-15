from io import BytesIO

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from fib_strategy import calculate_fib_levels

LEVEL_COLORS = {0.50: "#22c55e", 0.618: "#06b6d4", 0.786: "#f59e0b"}


def create_fib_chart(symbol, company, candles, impulse_low, impulse_high, signal):
    rows = candles[-32:]
    if not rows:
        raise ValueError("No candles available to draw the Fibonacci chart.")

    levels = calculate_fib_levels(impulse_low, impulse_high)
    figure, (axis, volume_axis) = plt.subplots(
        2, 1, figsize=(15, 9), dpi=180, sharex=True,
        gridspec_kw={"height_ratios": [4.2, 1], "hspace": 0.06}
    )
    figure.patch.set_facecolor("#0b1120")
    axis.set_facecolor("#0b1120")
    volume_axis.set_facecolor("#0b1120")

    signal_index = len(rows) - 1
    for index, candle in enumerate(rows):
        bullish = candle["close"] >= candle["open"]
        candle_color = "#16c784" if bullish else "#ea3943"
        axis.vlines(index, candle["low"], candle["high"], color=candle_color, linewidth=1.8, zorder=3)
        body_low = min(candle["open"], candle["close"])
        body_height = max(abs(candle["close"] - candle["open"]), max(candle["high"] - candle["low"], 0.01) * 0.025)
        axis.add_patch(Rectangle(
            (index - 0.34, body_low), 0.68, body_height,
            facecolor=candle_color, edgecolor=candle_color, linewidth=1.0, zorder=4
        ))
        volume_axis.bar(index, candle.get("volume", 0), width=0.68, color=candle_color, alpha=0.82, zorder=2)

    for ratio, price in levels.items():
        color = LEVEL_COLORS[ratio]
        active = ratio == signal["fib_ratio"]
        axis.axhline(price, color=color, linewidth=2.8 if active else 1.9,
                     linestyle="-" if active else "--", alpha=1 if active else 0.88, zorder=1)
        axis.text(
            1.012, price, f"{ratio:.3f}  ₹{price:.2f}",
            color=color, fontsize=11, fontweight="bold" if active else "normal",
            va="center", transform=axis.get_yaxis_transform(),
            bbox={"facecolor": "#0b1120", "edgecolor": color if active else "none",
                  "boxstyle": "round,pad=0.35", "alpha": 0.96}
        )

    axis.axhline(impulse_high, color="#94a3b8", linewidth=1.2, linestyle=":", alpha=0.85)
    axis.axhline(impulse_low, color="#94a3b8", linewidth=1.2, linestyle=":", alpha=0.85)
    axis.axvspan(signal_index - 0.45, signal_index + 0.45, color="#f8fafc", alpha=0.08, zorder=0)
    axis.scatter([signal_index], [signal["candle_low"]], marker="v", s=150,
                 color="#f8fafc", edgecolors="#0b1120", linewidths=1.2, zorder=6)
    axis.annotate(
        f"SWEEP {signal['fib_ratio']:.3f}",
        xy=(signal_index, signal["candle_low"]),
        xytext=(signal_index - 3.5, signal["candle_low"]),
        color="#f8fafc", fontsize=10, fontweight="bold",
        arrowprops={"arrowstyle": "->", "color": "#f8fafc", "lw": 1.4},
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "#172338", "edgecolor": "#64748b"}
    )

    axis.set_title(f"{symbol} · {company} | 15m Fibonacci sweep & reclaim",
                   color="#f8fafc", fontsize=17, fontweight="bold", loc="left", pad=18)
    axis.set_ylabel("Price (₹)", color="#cbd5e1", fontsize=12)
    axis.tick_params(axis="y", colors="#e2e8f0", labelsize=10)
    axis.yaxis.tick_right()
    axis.yaxis.set_label_position("right")
    axis.grid(axis="y", color="#334155", alpha=0.45, linewidth=0.8)
    axis.set_xlim(-0.8, len(rows) + 2.7)
    axis.margins(y=0.12)

    volume_axis.set_ylabel("Volume", color="#94a3b8", fontsize=10)
    volume_axis.tick_params(axis="y", colors="#94a3b8", labelsize=9)
    volume_axis.yaxis.tick_right()
    volume_axis.grid(axis="y", color="#334155", alpha=0.3, linewidth=0.6)
    volume_axis.set_xticks(range(len(rows)))
    volume_axis.set_xticklabels([candle["timestamp"].strftime("%H:%M") for candle in rows],
                                rotation=0, ha="center", fontsize=9, color="#cbd5e1")
    volume_axis.set_xlabel("Time (IST)", color="#cbd5e1", fontsize=11)

    for current_axis in (axis, volume_axis):
        for spine in current_axis.spines.values():
            spine.set_color("#334155")
    figure.subplots_adjust(left=0.055, right=0.84, top=0.91, bottom=0.11)

    buffer = BytesIO()
    figure.savefig(buffer, format="png", facecolor=figure.get_facecolor())
    plt.close(figure)
    buffer.seek(0)
    return buffer.getvalue()
