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
        f"🟢 <b>LIVE BUY-ORDER PRESSURE</b>\n"
        f"🏷️ <b>Signal:</b> <code>{html.escape(str(alert.get('signal_type', '')))}</code>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code>\n"
        f"💰 <b>Latest LTP:</b> <code>₹{float(alert['ltp']):.2f}</code>\n"
        f"📥 <b>Bid quantity within ₹0.30 below LTP:</b> <code>{int(alert['below_qty']):,}</code>\n"
        f"🧾 <b>Visible orders near LTP:</b> <code>{int(alert['below_orders']):,}</code>\n"
        f"⬆️ <b>Bid quantity above LTP:</b> <code>{int(alert['above_qty']):,}</code>\n\n"
        f"<b>Near-price bid levels:</b>\n" + ("\n".join(below_lines) if below_lines else "  • None")
        + "\n\n<b>Bid levels above LTP:</b>\n" + ("\n".join(above_lines) if above_lines else "  • None")
        + f"\n\n🕒 <code>{html.escape(str(alert['observed_at']))}</code>\n"
        + "⚠️ Aggregated displayed market depth only; not confirmed executions or a guaranteed buy signal."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_agent_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    kind = html.escape(str(alert.get("alert_type", "")))
    title = "🟡 <b>5M EARLY SETUP ALERT</b>" if alert.get("alert_type") == "EARLY_SETUP" else "🟢 <b>5M ENTRY CONFIRMED</b>"
    news = payload.get("news", {})
    volume = payload.get("volume", {})
    entry = payload.get("entry", {})
    headlines = news.get("headlines", [])[:2]
    headline_text = "\n".join("• " + html.escape(str(x.get("title", ""))) for x in headlines) or "• No recent headline found"
    message = (
        f"{title}\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code>\n"
        f"🏷️ <b>Alert:</b> <code>{kind}</code>\n"
        f"💰 <b>Reference price:</b> <code>₹{float(entry.get('reference_price') or 0):.2f}</code>\n"
        f"🧩 <b>FVG zone:</b> <code>₹{float(entry.get('fvg_low') or 0):.2f} – ₹{float(entry.get('fvg_high') or 0):.2f}</code>\n"
        f"🛑 <b>Invalidation:</b> <code>₹{float(entry.get('stop_loss') or 0):.2f}</code>\n"
        f"🎯 <b>2R reference target:</b> <code>₹{float(entry.get('target_2r') or 0):.2f}</code>\n\n"
        f"📦 <b>5m relative volume:</b> <code>{float(volume.get('relative_volume') or 0):.2f}x</code>\n"
        f"📊 <b>5D / 10D / 20D:</b> <code>{float(volume.get('return_5d') or 0):.2f}% / {float(volume.get('return_10d') or 0):.2f}% / {float(volume.get('return_20d') or 0):.2f}%</code>\n"
        f"📰 <b>News sentiment:</b> <code>{html.escape(str(news.get('sentiment', 'UNKNOWN')))}</code>\n"
        f"<b>Recent headlines:</b>\n{headline_text}\n\n"
        f"🕒 <code>{html.escape(str(alert.get('candle_time', '')))}</code>\n"
        "⚠️ Research alert only. Confirm live price, liquidity and risk manually; no order is placed."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_agent_news_digest(items):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    blocks = [
        "📰 <b>NEW-15 · 7-DAY STOCK NEWS DIGEST</b>",
        "Recent company headlines and a keyword-based tone check. Verify the linked source before trading."
    ]
    for item in items or []:
        news = item.get("news", {})
        symbol = html.escape(str(item.get("symbol", "")))
        company = html.escape(str(item.get("company", "")))
        sentiment = html.escape(str(news.get("sentiment", "UNKNOWN")))
        lines = [f"\n<b>{symbol} · {company}</b> — <b>{sentiment}</b>"]
        headlines = news.get("headlines", [])
        if not headlines:
            lines.append("• No matching headline found in the last 7 days.")
        for headline in headlines[:6]:
            title = html.escape(str(headline.get("title", "")))
            link = html.escape(str(headline.get("url", "")), quote=True)
            published = html.escape(str(headline.get("published", "Date unavailable")))
            if link.startswith("https://") or link.startswith("http://"):
                lines.append(f'• <a href="{link}">{title}</a> <i>({published})</i>')
            else:
                lines.append(f"• {title} <i>({published})</i>")
        if news.get("error"):
            lines.append("⚠️ News fetch issue: " + html.escape(str(news["error"])[:180]))
        blocks.append("\n".join(lines))
    messages = []
    current = ""
    for block in blocks:
        candidate = (current + "\n\n" + block).strip()
        if len(candidate) > 3800 and current:
            messages.append(current)
            current = block
        else:
            current = candidate
    if current:
        messages.append(current)
    results = []
    for message in messages:
        results.append(_post_telegram(
            url, token,
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML", "disable_web_page_preview": True}
        ))
    return {"messages_sent": len(results), "stocks_included": len(items or [])}
