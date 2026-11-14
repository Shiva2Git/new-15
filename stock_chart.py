from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import yfinance as yf

from angelone_provider import angelone_configured, get_15m_candles, get_nse_eq_token_map
from fib_strategy import FIB_LEVELS, normalize_candle_rows

IST = ZoneInfo("Asia/Kolkata")
CHART_LEVELS = (0.0, 0.236, 0.382, 0.50, 0.618, 0.786, 1.0)
LEVEL_COLORS = {
    0.0: "#94a3b8",
    0.236: "#ef4444",
    0.382: "#f59e0b",
    0.50: "#22c55e",
    0.618: "#06b6d4",
    0.786: "#f59e0b",
    1.0: "#94a3b8",
}

def _to_frame(rows):
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp")
    now = datetime.now(IST)
    if not frame.empty and frame["timestamp"].iloc[0].tzinfo is None:
        frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
    else:
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
    if frame["timestamp"].dt.date.iloc[0] == now.date():
        frame = frame[frame["timestamp"] + pd.Timedelta(minutes=15) <= now]
    return frame.reset_index(drop=True)

def fetch_selected_stock_candles(symbol, trade_date):
    if isinstance(trade_date, str):
        trade_date = date.fromisoformat(trade_date)
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date")

    if angelone_configured():
        token_map = get_nse_eq_token_map([symbol])
        token = token_map.get(symbol)
        if not token:
            raise RuntimeError(f"Angel One NSE EQ instrument token not found for {symbol}")
        request_end = datetime.combine(trade_date, time(15, 31), tzinfo=IST)
        raw = get_15m_candles(symbol, token, trade_date, request_end)
        candles = normalize_candle_rows(raw, IST)
        return _to_frame(candles), "Angel One SmartAPI"

    start = trade_date.isoformat()
    end = (trade_date + timedelta(days=1)).isoformat()
    data = yf.download(
        f"{symbol}.NS",
        start=start,
        end=end,
        interval="15m",
        auto_adjust=False,
        prepost=False,
        progress=False,
        threads=False,
        timeout=25,
    )
    if data is None or data.empty:
        return pd.DataFrame(), "Yahoo Finance (fallback)"
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    data = data.dropna(subset=["Open", "High", "Low", "Close"])
    index = pd.to_datetime(data.index)
    index = index.tz_localize(IST) if index.tz is None else index.tz_convert(IST)
    rows = []
    for timestamp, candle in data.iterrows():
        ts = timestamp
        if ts.tzinfo is None:
            ts = ts.tz_localize(IST)
        else:
            ts = ts.tz_convert(IST)
        rows.append({
            "timestamp": ts,
            "open": float(candle["Open"]),
            "high": float(candle["High"]),
            "low": float(candle["Low"]),
            "close": float(candle["Close"]),
            "volume": int(candle.get("Volume", 0) or 0),
        })
    return _to_frame(rows), "Yahoo Finance (fallback; verify timestamps)"

def build_stock_chart(frame, symbol, trade_date, impulse_low, impulse_high):
    if frame is None or frame.empty:
        raise ValueError("No 15-minute candles are available for this stock and date.")
    low = float(impulse_low)
    high = float(impulse_high)
    if high <= low:
        raise ValueError("Opening-candle high must be greater than its low.")

    frame = frame.copy().sort_values("timestamp").reset_index(drop=True)
    if "volume" not in frame.columns:
        frame["volume"] = 0
    frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce").fillna(0)
    price_range = high - low
    padding = max(price_range * 0.12, (high + low) * 0.0008, 0.05)
    y_min = min(float(frame["low"].min()), low) - padding
    y_max = max(float(frame["high"].max()), high) + padding

    figure = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.045,
        row_heights=[0.78, 0.22],
    )

    volume_colors = [
        "#16c784" if close >= open_price else "#ea3943"
        for open_price, close in zip(frame["open"], frame["close"])
    ]

    figure.add_trace(
        go.Candlestick(
            x=frame["timestamp"],
            open=frame["open"],
            high=frame["high"],
            low=frame["low"],
            close=frame["close"],
            name="15m candles",
            increasing_line_color="#16c784",
            decreasing_line_color="#ea3943",
            increasing_fillcolor="#16c784",
            decreasing_fillcolor="#ea3943",
            whiskerwidth=0.7,
            hovertemplate=(
                "<b>%{x|%H:%M} IST</b><br>"
                "Open: ₹%{open:.2f}<br>"
                "High: ₹%{high:.2f}<br>"
                "Low: ₹%{low:.2f}<br>"
                "Close: ₹%{close:.2f}<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )

    figure.add_trace(
        go.Bar(
            x=frame["timestamp"],
            y=frame["volume"],
            marker_color=volume_colors,
            name="Volume",
            opacity=0.82,
            hovertemplate="<b>%{x|%H:%M} IST</b><br>Volume: %{y:,.0f}<extra></extra>",
        ),
        row=2,
        col=1,
    )

    for ratio in CHART_LEVELS:
        price = high - price_range * ratio
        watched = ratio in FIB_LEVELS
        color = LEVEL_COLORS[ratio]
        label = f"{ratio:.3f}" if watched else f"{ratio:g}"
        figure.add_hline(
            y=price,
            line_color=color,
            line_width=2.2 if watched else 1,
            line_dash="solid" if watched else "dot",
            opacity=1 if watched else 0.55,
            row=1,
            col=1,
        )
        figure.add_annotation(
            x=0.835,
            xref="paper",
            y=price,
            yref="y",
            text=f"<b>{label}</b><br>₹{price:.2f}" if watched else f"{label} · ₹{price:.2f}",
            showarrow=False,
            xanchor="left",
            align="left",
            font={"color": color, "size": 12 if watched else 10},
            bgcolor="rgba(11,17,32,0.92)",
            bordercolor=color if watched else "rgba(148,163,184,0.25)",
            borderwidth=1 if watched else 0,
            borderpad=4,
            row=1,
            col=1,
        )

    figure.add_hline(
        y=high,
        line_color="#94a3b8",
        line_width=1,
        line_dash="dash",
        opacity=0.7,
        row=1,
        col=1,
    )
    figure.add_hline(
        y=low,
        line_color="#94a3b8",
        line_width=1,
        line_dash="dash",
        opacity=0.7,
        row=1,
        col=1,
    )

    figure.update_layout(
        title={
            "text": f"<b>{symbol}</b>  ·  15-minute price action  ·  {trade_date:%d %b %Y}",
            "x": 0.015,
            "xanchor": "left",
            "font": {"size": 21, "color": "#f8fafc"},
        },
        template="plotly_dark",
        height=900,
        autosize=True,
        margin={"l": 24, "r": 24, "t": 78, "b": 54},
        uirevision=f"{symbol}-{trade_date}",
        paper_bgcolor="#0b1120",
        plot_bgcolor="#0b1120",
        hovermode="x unified",
        hoverlabel={"bgcolor": "#172338", "font": {"color": "#f8fafc", "size": 12}},
        legend={"orientation": "h", "y": 1.015, "x": 0.02, "font": {"size": 11}},
        xaxis_rangeslider_visible=False,
        bargap=0.16,
        dragmode="pan",
    )

    figure.update_xaxes(
        domain=[0, 0.81],
        showgrid=True,
        gridcolor="rgba(148,163,184,0.08)",
        rangeslider_visible=False,
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#94a3b8",
    )
    figure.update_xaxes(
        title_text="Time (IST)",
        row=2,
        col=1,
        tickformat="%H:%M",
        tickfont={"size": 11, "color": "#cbd5e1"},
        showline=True,
        linecolor="#475569",
    )
    figure.update_yaxes(
        title_text="Price (₹)",
        range=[y_min, y_max],
        tickformat=",.2f",
        tickfont={"size": 12, "color": "#e2e8f0"},
        title_font={"size": 13},
        side="right",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        showgrid=True,
        gridcolor="rgba(100,116,139,0.22)",
        zeroline=False,
        row=1,
        col=1,
    )
    figure.update_yaxes(
        title_text="Volume",
        tickformat="~s",
        tickfont={"size": 10, "color": "#94a3b8"},
        title_font={"size": 11},
        showgrid=True,
        gridcolor="rgba(100,116,139,0.16)",
        zeroline=False,
        row=2,
        col=1,
    )
    return figure
