import requests

from constant import get_telegram_credentials


def _telegram_api(method):
    credentials = get_telegram_credentials(required=True)
    token = credentials["bot_token"]
    return f"https://api.telegram.org/bot{token}/{method}", credentials["chat_id"], token


def _post_telegram(url, token, **kwargs):
    try:
        response = requests.post(url, timeout=60, **kwargs)
        try:
            result = response.json()
        except ValueError:
            result = {}
        if response.status_code >= 400 or result.get("ok") is not True:
            description = result.get("description") or f"Telegram HTTP error {response.status_code}."
            description = str(description).replace(token, "[hidden]")
            raise RuntimeError(description)
        return result
    except requests.Timeout:
        raise RuntimeError("Telegram request timed out. Check the connection and try again.") from None
    except requests.RequestException:
        raise RuntimeError("Could not reach Telegram. Check the app network connection.") from None


def send_telegram_test_message():
    url, chat_id, token = _telegram_api("sendMessage")
    return _post_telegram(
        url,
        token,
        json={
            "chat_id": chat_id,
            "text": (
                "🚀 <b>NEW-15 TELEGRAM CONNECTION</b>\n\n"
                "✅ <b>Status:</b> Connected successfully\n"
                "📊 <b>Scanner:</b> NSE Opening Momentum\n"
                "🕯️ <b>Timeframe:</b> 15-minute candles\n"
                "🎯 <b>Alerts:</b> Fibonacci 0.500 / 0.618 / 0.786"
            ),
            "parse_mode": "HTML",
        },
    )


def send_fib_alert_photo(image_bytes, caption):
    url, chat_id, token = _telegram_api("sendPhoto")
    return _post_telegram(
        url,
        token,
        data={
            "chat_id": chat_id,
            "caption": caption[:1024],
            "parse_mode": "HTML",
        },
        files={"photo": ("nse_fib_sweep.png", image_bytes, "image/png")},
    )



def send_orderbook_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert["symbol"]))
    levels = sorted(alert.get("below_levels", []), key=lambda x: x["price"], reverse=True)
    above = sorted(alert.get("above_levels", []), key=lambda x: x["price"], reverse=True)
    below_lines = [f"  • ₹{float(x['price']):.2f} — {int(x['quantity']):,} shares / {int(x['orders'])} orders" for x in levels[:8]]
    above_lines = [f"  • ₹{float(x['price']):.2f} — {int(x['quantity']):,} shares / {int(x['orders'])} orders" for x in above[:5]]
    message = (
        f"🟢 <b>LIVE BUY-ORDER PRESSURE</b>\\n"
        f"🏷️ <b>Signal:</b> <code>{html.escape(str(alert.get('signal_type', '')))}</code>\\n\\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code>\\n"
        f"💰 <b>Latest LTP:</b> <code>₹{float(alert['ltp']):.2f}</code>\\n"
        f"📥 <b>Bid quantity within ₹0.30 below LTP:</b> <code>{int(alert['below_qty']):,}</code>\\n"
        f"🧾 <b>Visible orders near LTP:</b> <code>{int(alert['below_orders']):,}</code>\\n"
        f"⬆️ <b>Bid quantity above LTP:</b> <code>{int(alert['above_qty']):,}</code>\\n\\n"
        f"<b>Near-price bid levels:</b>\\n" + ("\\n".join(below_lines) if below_lines else "  • None")
        + "\\n\\n<b>Bid levels above LTP:</b>\\n" + ("\\n".join(above_lines) if above_lines else "  • None")
        + f"\\n\\n🕒 <code>{html.escape(str(alert['observed_at']))}</code>\\n"
        + "⚠️ Aggregated displayed market depth only; not confirmed executions or a guaranteed buy signal."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})
