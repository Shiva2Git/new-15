from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import yfinance as yf

from angelone_provider import angelone_configured, get_15m_candles, get_nse_eq_token_map
from fib_strategy import FIB_LEVELS, normalize_candle_rows

IST = ZoneInfo("Asia/Kolkata")
CHART_LEVELS = (0.0, 0.50, 0.618, 0.786, 1.0)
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
    if frame.empty:
        return frame
    if frame["timestamp"].iloc[0].tzinfo is None:
        frame["timestamp"] = frame["timestamp"].dt.tz_localize(IST)
    else:
        frame["timestamp"] = frame["timestamp"].dt.tz_convert(IST)
    now = datetime.now(IST)
    if frame["timestamp"].dt.date.iloc[0] == now.date():
        frame = frame[frame["timestamp"] + pd.Timedelta(minutes=15) <= now]
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame.columns:
            frame[column] = 0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"])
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
        token = token_map.get(symbol.upper())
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
    rows = []
    for timestamp, candle in data.iterrows():
        ts = pd.Timestamp(timestamp)
        ts = ts.tz_localize(IST) if ts.tzinfo is None else ts.tz_convert(IST)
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
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame.get(column, 0), errors="coerce").fillna(0)
    last = frame.iloc[-1]
    last_close = float(last["close"])
    price_range = high - low
    padding = max(price_range * 0.12, (high + low) * 0.0008, 0.05)
    y_min = min(float(frame["low"].min()), low) - padding
    y_max = max(float(frame["high"].max()), high) + padding
    volume_colors = [
        "#16a34a" if close >= open_price else "#ef4444"
        for open_price, close in zip(frame["open"], frame["close"])
    ]

    figure = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.035,
        row_heights=[0.79, 0.21],
    )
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
            whiskerwidth=0.55,
            customdata=frame[["volume"]].to_numpy(),
            hovertemplate=(
                "<b>%{x|%d %b %Y %H:%M} IST</b><br>"
                "OPEN  ₹%{open:,.2f}<br>"
                "HIGH  ₹%{high:,.2f}<br>"
                "LOW   ₹%{low:,.2f}<br>"
                "CLOSE ₹%{close:,.2f}<br>"
                "VOLUME %{customdata[0]:,.0f}<extra></extra>"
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
            opacity=0.72,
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
            line={"color": color, "width": 2 if watched else 1, "dash": "solid" if watched else "dot"},
            opacity=1 if watched else 0.48,
            row=1,
            col=1,
        )
        figure.add_annotation(
            x=1.005,
            xref="paper",
            y=price,
            yref="y",
            text=f"<b>{label}</b> · ₹{price:,.2f}",
            showarrow=False,
            xanchor="left",
            align="left",
            font={"color": color, "size": 11 if watched else 9},
            bgcolor="rgba(11,17,32,0.94)",
            bordercolor=color if watched else "rgba(148,163,184,0.20)",
            borderwidth=1 if watched else 0,
            borderpad=3,
            row=1,
            col=1,
        )

    figure.add_hline(
        y=last_close,
        line={"color": "#f59e0b", "width": 1.5, "dash": "dash"},
        annotation_text=f"LAST ₹{last_close:,.2f}",
        annotation_position="top left",
        row=1,
        col=1,
    )
    figure.add_hline(y=high, line={"color": "#94a3b8", "width": 1, "dash": "dash"}, opacity=0.65, row=1, col=1)
    figure.add_hline(y=low, line={"color": "#94a3b8", "width": 1, "dash": "dash"}, opacity=0.65, row=1, col=1)

    figure.update_layout(
        title={
            "text": f"<b>{symbol}</b> · 15-minute price action · {trade_date:%d %b %Y}",
            "x": 0.015,
            "xanchor": "left",
            "font": {"size": 20, "color": "#f8fafc"},
        },
        template="plotly_dark",
        height=900,
        autosize=True,
        margin={"l": 24, "r": 178, "t": 76, "b": 52},
        uirevision=f"{symbol}-{trade_date}",
        paper_bgcolor="#0b1220",
        plot_bgcolor="#0f172a",
        hovermode="x unified",\n        hoverdistance=30,\n        spikedistance=-1,
        hoverlabel={"bgcolor": "#172338", "font": {"color": "#f8fafc", "size": 12}},
        legend={"orientation": "h", "y": 1.02, "x": 0.02, "font": {"size": 11}},
        xaxis_rangeslider_visible=False,
        bargap=0.12,
        dragmode="pan",\n        modebar={"orientation": "v", "bgcolor": "rgba(15,23,42,0.75)", "color": "#cbd5e1", "activecolor": "#22c55e"},
        font={"family": "Arial", "color": "#e2e8f0"},
    )
    figure.update_xaxes(
        showgrid=True,
        gridcolor="rgba(148,163,184,0.09)",
        rangeslider_visible=False,
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#94a3b8",
        tickformat="%H:%M",
        tickfont={"size": 12, "color": "#cbd5e1"},
    )
    figure.update_xaxes(title_text="Time (IST)", row=2, col=1)
    figure.update_yaxes(
        title_text="Price (₹)",
        range=[y_min, y_max],
        tickformat=",.2f",
        tickfont={"size": 13, "color": "#e2e8f0"},
        title_font={"size": 12},
        side="right",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        showgrid=True,
        gridcolor="rgba(100,116,139,0.20)",
        zeroline=False,
        row=1,
        col=1,
    )
    figure.update_yaxes(
        title_text="Volume",
        tickformat="~s",
        tickfont={"size": 10, "color": "#94a3b8"},
        title_font={"size": 11},
        side="right",
        showgrid=True,
        gridcolor="rgba(100,116,139,0.14)",
        zeroline=False,
        row=2,
        col=1,
    )
    return figure
