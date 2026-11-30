import html
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from angelone_provider import get_15m_candles, get_nse_eq_token_map
from database import claim_fib_alert, finish_fib_alert, get_watchlist
from fib_chart import create_fib_chart
from fib_strategy import calculate_fib_levels, detect_fib_reversal_sequences, normalize_candle_rows
from opening_range_strategy import is_opening_gain_eligible
from telegram_alerts import send_fib_alert_photo

from global_settings import get_global_settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def monitor_fibonacci_watchlist(trade_date=None):
    if not get_global_settings()["strategy_2_enabled"]:
        return {"enabled": False, "checked": 0, "alerts_sent": 0, "errors": ["Fibonacci Reversal strategy is disabled in Global Settings."]}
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
        return {"stocks": 0, "checked": 0, "alerts_sent": 0, "pending_sweeps": 0, "errors": ["Today's opening watchlist is empty."]}

    symbols = [row["symbol"] for row in watchlist]
    token_map = get_nse_eq_token_map(symbols)
    stats = {"stocks": len(watchlist), "checked": 0, "alerts_sent": 0, "pending_sweeps": 0, "errors": [], "missing_tokens": []}

    for stock in watchlist:
        symbol = stock["symbol"]
        token = token_map.get(symbol)
        if not token:
            stats["missing_tokens"].append(symbol)
            continue
        try:
            raw = get_15m_candles(symbol, token, trade_date, now)
            candles = normalize_candle_rows(raw, IST)
            eligibility_candle = next((c for c in candles if c["timestamp"].date() == trade_date and c["timestamp"].time().replace(tzinfo=None) == time(9, 15)), None)
            completed = [
                candle for candle in candles
                if candle["timestamp"].date() == trade_date
                and time(9, 15) <= candle["timestamp"].time().replace(tzinfo=None) < time(15, 30)
                and candle["timestamp"] + timedelta(minutes=15) <= now
            ]
            stats["checked"] += 1
            if not is_opening_gain_eligible(eligibility_candle):
                continue
            if len(completed) < 5:
                continue

            opening_low = float(eligibility_candle["low"])
            opening_high = float(eligibility_candle["high"])
            fib_levels = calculate_fib_levels(opening_low, opening_high)
            signals = detect_fib_reversal_sequences(completed, fib_levels)
            sweep_count = sum(
                1 for candle in completed
                if any(float(candle["low"]) < level and float(candle["close"]) > level for level in fib_levels.values())
            )
            stats["pending_sweeps"] += max(0, sweep_count - len(signals))

            for signal in signals:
                confirmation_completed_at = signal["candle_time"] + timedelta(minutes=15)
                signal_age = now - confirmation_completed_at
                if signal_age < timedelta(0) or signal_age > timedelta(minutes=20):
                    logger.info("Skipping stale Fibonacci signal for %s at %s (age %s)", symbol, signal["candle_time"], signal_age)
                    continue
                confirmation = next(c for c in completed if c["timestamp"] == signal["candle_time"])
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
                    "volume": confirmation["volume"],
                    "sweep_time": signal["sweep_time"].isoformat(),
                    "sweep_low": signal["sweep_low"],
                    "sweep_close": signal["sweep_close"],
                    "swept_levels": ", ".join(
                        f"{item['ratio']:.3f} @ ₹{item['price']:.2f}"
                        for item in signal.get("swept_levels", [])
                    ),
                }
                if not claim_fib_alert(alert):
                    continue
                try:
                    visible_candles = [item for item in completed if item["timestamp"] <= signal["candle_time"]]
                    chart = create_fib_chart(
                        symbol, stock["company"] or "", visible_candles,
                        opening_low, opening_high, signal,
                    )
                    safe_company = html.escape(str(stock["company"] or symbol))
                    caption = (
                        f"🟢 <b>15M SELL-SIDE REVERSAL BUY CONFIRMED</b>\n\n"
                        f"📌 <b>Stock:</b> <code>{symbol}</code> · {safe_company}\n"
                        f"🎯 <b>Actual swept Fib:</b> <code>{signal['fib_ratio']:.3f}</code> at <code>₹{signal['fib_price']:.2f}</code>\n"
                        f"📊 <b>All swept levels:</b> <code>{alert['swept_levels'] or '—'}</code>\n"
                        f"🧹 <b>Sell-side sweep:</b> <code>{signal['sweep_time'].strftime('%H:%M')} IST</code> · low <code>₹{signal['sweep_low']:.2f}</code>\n"
                        f"🧭 <b>Previous candle:</b> no bullish sweep at a watched Fib level\n"
                        f"📐 <b>Breakout:</b> third candle closed above previous candle high <code>₹{signal['structure_break_level']:.2f}</code>\n"
                        f"📈 <b>Follow-through:</b> next candle closed bullish above breakout close\n\n"
                        f"🕯️ <b>Confirmation:</b> <code>{signal['candle_time'].strftime('%H:%M')} IST</code>\n"
                        f"💰 <b>BUY reference:</b> <code>₹{signal['candle_close']:.2f}</code>\n"
                        f"🛑 <b>Invalidation:</b> <code>₹{signal['invalidation_price']:.2f}</code> (sweep low)\n"
                        f"📦 <b>Confirmation volume:</b> <code>{int(confirmation['volume']):,}</code>\n"
                        f"⏱️ <b>Bars after sweep:</b> <code>{signal['confirmation_bars']}</code>\n\n"
                        f"📍 <b>09:15 candle Fib anchors:</b> <code>₹{opening_low:.2f} – ₹{opening_high:.2f}</code>\n"
                        f"📅 <b>Date:</b> <code>{trade_date.isoformat()}</code>\n"
                        "⚠️ <b>Research alert only:</b> no order is placed; confirmation does not guarantee continuation."
                    )
                    from ml_learning import enrich_signal_with_models
                    alert = enrich_signal_with_models(alert, "strategy_2", completed)
                    model_note = alert.get("local_model_prediction", {})
                    if model_note.get("available"):
                        caption += "\n🧠 <b>Local model P(positive):</b> <code>{:.1%}</code>".format(model_note["probability_positive"])
                    telegram_result = send_fib_alert_photo(chart, caption)
                    telegram_message = telegram_result.get("result", {})
                    telegram_chat = telegram_message.get("chat", {})
                    message_id = telegram_message.get("message_id")
                    delivered_chat_id = telegram_chat.get("id")
                    if message_id is None or delivered_chat_id is None:
                        raise RuntimeError("Telegram API did not return a message ID and destination chat ID.")
                    finish_fib_alert(
                        trade_date.isoformat(), symbol, alert["candle_time"], alert["fib_ratio"],
                        "sent", "", message_id=message_id, chat_id=delivered_chat_id
                    )
                    stats["alerts_sent"] += 1
                except Exception as exc:
                    finish_fib_alert(trade_date.isoformat(), symbol, alert["candle_time"], alert["fib_ratio"], "failed", str(exc))
                    stats["errors"].append(f"{symbol} {signal['fib_ratio']:.3f}: Telegram/chart failed: {exc}")
        except Exception as exc:
            logger.exception("Fibonacci monitor failed for %s", symbol)
            stats["errors"].append(f"{symbol}: {exc}")

    return stats
