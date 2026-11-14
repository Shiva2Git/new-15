import html
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from database import claim_fib_alert, finish_fib_alert, get_watchlist, get_fib_alerts
from fib_chart import create_fib_chart
from fib_strategy import detect_bullish_sweeps, normalize_candle_rows
from telegram_alerts import send_fib_alert_photo

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

def monitor_fibonacci_watchlist(trade_date=None):
    now = datetime.now(IST)
    trade_date = trade_date or now.date()
    if isinstance(trade_date, datetime):
        trade_date = trade_date.date()
    if trade_date != now.date():
        raise RuntimeError("Live Fibonacci monitoring only runs for today's opening watchlist.")
    if now.time() < time(9, 46):
        raise RuntimeError("Fibonacci monitoring starts at 9:46 AM IST.")
    if now.time() > time(15, 31):
        raise RuntimeError("NSE monitoring window has ended for today.")

    watchlist = get_watchlist(trade_date.isoformat())
    if not watchlist:
        return {"stocks": 0, "checked": 0, "alerts_sent": 0, "errors": ["Today's opening watchlist is empty."]}

    symbols = [row["symbol"] for row in watchlist]
    token_map = get_nse_eq_token_map(symbols)
    stats = {"stocks": len(watchlist), "checked": 0, "alerts_sent": 0, "errors": [], "missing_tokens": []}

    for stock in watchlist:
        symbol = stock["symbol"]
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            continue
        try:
            raw = get_15m_candles(symbol, token, trade_date, now)
            candles = normalize_candle_rows(raw, IST)
            completed = [
                candle for candle in candles
                if candle["timestamp"].date() == trade_date
                and candle["timestamp"].time() >= time(9, 30)
                and candle["timestamp"] + timedelta(minutes=15) <= now
            ]
            stats["checked"] += 1
            for candle in completed:
                fib_levels = {
                    0.50: float(stock["high"]) - (float(stock["high"]) - float(stock["low"])) * 0.50,
                    0.618: float(stock["high"]) - (float(stock["high"]) - float(stock["low"])) * 0.618,
                    0.786: float(stock["high"]) - (float(stock["high"]) - float(stock["low"])) * 0.786,
                }
                signals = detect_bullish_sweeps(candle, fib_levels)
                for signal in signals:
                    alert = {
                        "trade_date": trade_date.isoformat(),
                        "symbol": symbol,
                        "company": stock["company"] or "",
                        "candle_time": signal["candle_time"].isoformat(),
                        "fib_ratio": signal["fib_ratio"],
                        "fib_price": signal["fib_price"],
                        "signal_price": signal["candle_close"],
                        "candle_open": signal["candle_open"],
                        "candle_high": signal["candle_high"],
                        "candle_low": signal["candle_low"],
                        "candle_close": signal["candle_close"],
                        "volume": candle["volume"],
                    }
                    if not claim_fib_alert(alert):
                        continue
                    try:
                        visible_candles = [item for item in candles if item["timestamp"] <= signal["candle_time"]]
                        chart = create_fib_chart(
                            symbol, stock["company"] or "", visible_candles,
                            float(stock["low"]), float(stock["high"]), signal,
                        )
                        safe_company = html.escape(str(stock["company"] or symbol))
                        caption = (
                            f"🟢 <b>15M FIBONACCI SWEEP ALERT</b>\\n\\n"
                            f"📌 <b>Stock:</b> <code>{symbol}</code> · {safe_company}\\n"
                            f"🎯 <b>Level swept:</b> <code>{signal['fib_ratio']:.3f}</code>\\n"
                            f"💰 <b>Fib price:</b> <code>₹{signal['fib_price']:.2f}</code>\\n"
                            f"🟢 <b>Signal close:</b> <code>₹{signal['candle_close']:.2f}</code>\\n\\n"
                            f"🕯️ <b>15m candle:</b> <code>{signal['candle_time'].strftime('%H:%M')} IST</code>\\n"
                            f"🔓 <b>Open:</b> <code>₹{signal['candle_open']:.2f}</code>\\n"
                            f"📈 <b>High:</b> <code>₹{signal['candle_high']:.2f}</code>\\n"
                            f"📉 <b>Low:</b> <code>₹{signal['candle_low']:.2f}</code>\\n"
                            f"💵 <b>Close:</b> <code>₹{signal['candle_close']:.2f}</code>\\n"
                            f"📦 <b>Volume:</b> <code>{int(candle['volume']):,}</code>\\n\\n"
                            f"📍 <b>Opening range:</b> <code>₹{float(stock['low']):.2f} – ₹{float(stock['high']):.2f}</code>\\n"
                            f"📅 <b>Date:</b> <code>{trade_date.isoformat()}</code>\\n"
                            "✅ <b>Condition:</b> Wick below Fibonacci support and 15m close reclaimed above it."
                        )
                        send_fib_alert_photo(chart, caption)
                        finish_fib_alert(trade_date.isoformat(), symbol, alert["candle_time"], alert["fib_ratio"], "sent", "")
                        stats["alerts_sent"] += 1
                    except Exception as exc:
                        finish_fib_alert(trade_date.isoformat(), symbol, alert["candle_time"], alert["fib_ratio"], "failed", str(exc))
                        stats["errors"].append(f"{symbol} {signal['fib_ratio']:.3f}: Telegram/chart failed: {exc}")
        except Exception as exc:
            logger.exception("Fibonacci monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")

    return stats
