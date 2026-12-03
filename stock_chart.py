from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import yfinance as yf

from constant import angelone_configured
from angelone_provider import get_15m_candles, get_nse_eq_token_map, get_historical_candles
from global_settings import YFINANCE_INTERVALS, TIMEFRAME_MINUTES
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


def _to_frame(rows, timeframe="15m"):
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
        frame = frame[frame["timestamp"] + pd.Timedelta(minutes=TIMEFRAME_MINUTES.get(timeframe, 15)) <= now]
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame.columns:
            frame[column] = 0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"])
    return frame.reset_index(drop=True)


def fetch_selected_stock_candles(symbol, trade_date, timeframe="15m"):
    timeframe = str(timeframe).strip().lower()
    if timeframe not in YFINANCE_INTERVALS:
        raise ValueError("timeframe must be 5m, 15m or 1h")
    if isinstance(trade_date, str):
        trade_date = date.fromisoformat(trade_date)
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if not isinstance(trade_date, date):
        raise TypeError("trade_date must be a date")

    angelone_error = None
    if angelone_configured():
        try:
            token_map = get_nse_eq_token_map([symbol])
            token = token_map.get(symbol.upper())
            if not token:
                raise RuntimeError(f"Angel One NSE EQ instrument token not found for {symbol}")
            request_end = datetime.combine(trade_date, time(15, 31), tzinfo=IST)
            interval_names = {"5m": "FIVE_MINUTE", "15m": "FIFTEEN_MINUTE", "1h": "ONE_HOUR"}
            raw = get_historical_candles(symbol, token, interval_names[timeframe], f"{trade_date.isoformat()} 09:15", request_end.strftime("%Y-%m-%d %H:%M"))
            candles = normalize_candle_rows(raw, IST)
            frame = _to_frame(candles, timeframe)
            if not frame.empty:
                return frame, "Angel One SmartAPI"
            angelone_error = "Angel One returned no completed candles."
        except Exception as exc:
            angelone_error = str(exc)

    start = trade_date.isoformat()
    end = (trade_date + timedelta(days=1)).isoformat()
    data = yf.download(
        f"{symbol}.NS",
        start=start,
        end=end,
        interval=YFINANCE_INTERVALS[timeframe],
        auto_adjust=False,
        prepost=False,
        progress=False,
        threads=False,
        timeout=25,
    )
    if data is None or data.empty:
        if angelone_error:
            raise RuntimeError(
                f"Angel One chart request failed: {angelone_error}. "
                "Yahoo Finance fallback also returned no candles."
            )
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
    frame = _to_frame(rows, timeframe)
    source = "Yahoo Finance fallback after Angel One rate limit" if angelone_error else "Yahoo Finance (fallback; verify timestamps)"
    if frame.empty and angelone_error:
        raise RuntimeError(f"Angel One chart request failed: {angelone_error}. Yahoo Finance fallback returned no valid candles.")
    return frame, source


def build_stock_chart(frame, symbol, trade_date, impulse_low, impulse_high, timeframe="15m", opening_ranges=None):
    if frame is None or frame.empty:
        raise ValueError("No candles are available for this stock and date.")

    low = float(impulse_low)
    high = float(impulse_high)
    if high <= low:
        raise ValueError("Opening-candle high must be greater than its low.")

    frame = frame.copy().sort_values("timestamp").reset_index(drop=True)
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame.columns:
            frame[column] = 0
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"])
    if frame.empty:
        raise ValueError("The candle provider returned invalid OHLC data.")

    last = frame.iloc[-1]
    last_close = float(last["close"])
    price_range = high - low
    levels = {ratio: high - price_range * ratio for ratio in CHART_LEVELS}
    candle_min = float(frame["low"].min())
    candle_max = float(frame["high"].max())
    range_levels = [float(value) for item in (opening_ranges or []) for value in (item.get("high"), item.get("low")) if value is not None]
    visible_min = min([candle_min, *levels.values(), *range_levels])
    visible_max = max([candle_max, *levels.values(), *range_levels])
    padding = max((visible_max - visible_min) * 0.07, abs(last_close) * 0.001, 0.05)
    y_min = visible_min - padding
    y_max = visible_max + padding

    volume_colors = [
        "#16a34a" if float(close) >= float(open_price) else "#ef4444"
        for open_price, close in zip(frame["open"], frame["close"])
    ]

    figure = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.025,
        row_heights=[0.80, 0.20],
    )

    figure.add_trace(
        go.Candlestick(
            x=frame["timestamp"],
            open=frame["open"],
            high=frame["high"],
            low=frame["low"],
            close=frame["close"],
            name=f"{timeframe} candles",
            increasing_line_color="#16a34a",
            decreasing_line_color="#ef4444",
            increasing_fillcolor="#16a34a",
            decreasing_fillcolor="#ef4444",
            whiskerwidth=0.45,
            customdata=frame[["volume"]].to_numpy(),
            hovertemplate=(
                "<b>%{x|%d %b %Y %H:%M} IST</b><br>"
                "Open: ₹%{open:,.2f}<br>"
                "High: ₹%{high:,.2f}<br>"
                "Low: ₹%{low:,.2f}<br>"
                "Close: ₹%{close:,.2f}<br>"
                "Volume: %{customdata[0]:,.0f}<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )

    figure.add_trace(
        go.Bar(
            x=frame["timestamp"],
            y=frame["volume"].fillna(0),
            marker_color=volume_colors,
            opacity=0.72,
            name="Volume",
            hovertemplate="%{x|%H:%M} IST<br>Volume: %{y:,.0f}<extra></extra>",
        ),
        row=2,
        col=1,
    )

    for ratio in CHART_LEVELS:
        price = levels[ratio]
        watched = ratio in FIB_LEVELS
        color = LEVEL_COLORS[ratio]
        figure.add_hline(
            y=price,
            line={
                "color": color,
                "width": 1.8 if watched else 1,
                "dash": "solid" if watched else "dot",
            },
            opacity=0.95 if watched else 0.5,
            annotation_text=f"{ratio:.3f}  ₹{price:,.2f}" if watched else None,
            annotation_position="top left",
            annotation_font={"color": color, "size": 10},
            row=1,
            col=1,
        )

    for opening_range in opening_ranges or []:
        label = str(opening_range.get("label", "Opening"))
        for side, value in (("HIGH", opening_range.get("high")), ("LOW", opening_range.get("low"))):
            if value is None:
                continue
            price = float(value)
            figure.add_hline(
                y=price,
                line={"color": "#3b82f6", "width": 2.2, "dash": "solid"},
                annotation_text=f"{label} {side}  ₹{price:,.2f}",
                annotation_position="top left" if side == "HIGH" else "bottom left",
                annotation_font={"color": "#60a5fa", "size": 11},
                row=1,
                col=1,
            )

    figure.add_hline(
        y=last_close,
        line={"color": "#f59e0b", "width": 1.4, "dash": "dash"},
        annotation_text=f"LAST  ₹{last_close:,.2f}",
        annotation_position="bottom left",
        annotation_font={"color": "#fbbf24", "size": 11},
        row=1,
        col=1,
    )

    figure.update_layout(
        title={
            "text": f"<b>{symbol}</b>  ·  {timeframe} candles  ·  {trade_date:%d %b %Y}",
            "x": 0.01,
            "xanchor": "left",
            "font": {"size": 19, "color": "#f8fafc"},
        },
        height=720,
        autosize=True,
        template="plotly_dark",
        paper_bgcolor="#0b1220",
        plot_bgcolor="#0f172a",
        margin={"l": 16, "r": 28, "t": 58, "b": 24},
        uirevision=f"{symbol}-{trade_date}",
        hovermode="x unified",
        hoverlabel={"bgcolor": "#172338", "font": {"color": "#f8fafc", "size": 12}},
        legend={"orientation": "h", "y": 1.02, "x": 0.01},
        xaxis_rangeslider_visible=False,
        bargap=0.10,
        dragmode="pan",
        font={"family": "Arial", "size": 12, "color": "#e2e8f0"},
    )

    figure.update_xaxes(
        showgrid=True,
        gridcolor="rgba(148,163,184,0.10)",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikethickness=1,
        spikecolor="#94a3b8",
        tickformat="%H:%M",
        tickfont={"size": 11, "color": "#cbd5e1"},
        rangeslider_visible=False,
    )
    figure.update_xaxes(title_text="Time (IST)", row=2, col=1)
    figure.update_yaxes(
        title_text="Price (₹)",
        range=[y_min, y_max],
        tickformat=",.2f",
        side="right",
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        showgrid=True,
        gridcolor="rgba(148,163,184,0.12)",
        zeroline=False,
        tickfont={"size": 12, "color": "#e2e8f0"},
        row=1,
        col=1,
    )
    figure.update_yaxes(
        title_text="Volume",
        tickformat="~s",
        side="right",
        showgrid=True,
        gridcolor="rgba(148,163,184,0.10)",
        zeroline=False,
        tickfont={"size": 10, "color": "#94a3b8"},
        row=2,
        col=1,
    )
    return figure
