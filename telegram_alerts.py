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
    result = _post_telegram(
        url,
        token,
        data={
            "chat_id": chat_id,
            "caption": caption[:1024],
            "parse_mode": "HTML",
        },
        files={"photo": ("nse_fib_sweep.png", image_bytes, "image/png")},
    )
    message = result.get("result", {})
    delivered_chat = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    if delivered_chat is None or message_id is None:
        raise RuntimeError("Telegram returned success without a verifiable destination chat and message ID.")
    try:
        if str(int(delivered_chat)) != str(int(chat_id)):
            raise RuntimeError(
                f"Telegram delivered the Fibonacci alert to chat {delivered_chat}, "
                f"but the configured chat is {chat_id}."
            )
    except ValueError:
        if str(delivered_chat) != str(chat_id):
            raise RuntimeError("Telegram delivered the Fibonacci alert to a different configured destination.")
    return result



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



def send_opening_range_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    signal = payload
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    message = (
        "🟢 <b>15M OPENING-RANGE BUY BREAKOUT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"🕯️ <b>First 15m candle:</b> bullish close ₹{float(signal['first_close']):.2f} "
        f"inside ₹{float(signal['first_low']):.2f}–₹{float(signal['first_high']):.2f}\n"
        f"🕯️ <b>Second 15m candle:</b> close ₹{float(signal['second_close']):.2f} inside first range; "
        f"lower wick ₹{float(signal['sell_side_wick']):.2f}\n"
        f"📍 <b>Second-candle range:</b> ₹{float(signal['range_low']):.2f}–₹{float(signal['range_high']):.2f}\n"
        f"🚀 <b>Breakout:</b> 5m high ₹{float(signal['breakout_5m_high']):.2f} crossed above "
        f"₹{float(signal['entry_level']):.2f}\n"
        f"💰 <b>Entry reference:</b> ₹{float(signal['entry_level']):.2f}\n"
        f"🛑 <b>Invalidation reference:</b> ₹{float(signal['invalidation_level']):.2f}\n"
        f"🎯 <b>Illustrative 2R target:</b> ₹{float(signal['target_2r_reference']):.2f}\n"
        f"🕒 <b>Breakout candle:</b> {html.escape(str(signal['breakout_5m_time']))}\n\n"
        "⚠️ <b>Research alert only:</b> no order is placed. Confirm the live quote, spread and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})



def send_backtest_report(trade_date, results, scanned, missing, errors=None):
    import html

    url, chat_id, token = _telegram_api("sendMessage")
    results = results or []
    blocks = [
        "🧪 <b>NEW-15 · HISTORICAL STRATEGY SCAN</b>",
        f"📅 <b>Selected session:</b> <code>{html.escape(str(trade_date))}</code>",
        f"🔎 <b>Stocks scanned:</b> {int(scanned)}",
        f"📦 <b>Stocks without archive data:</b> {int(missing)}",
        f"✅ <b>Matching stocks:</b> {len(results)}",
    ]
    for item in results:
        symbol = html.escape(str(item.get("symbol", "")))
        company = html.escape(str(item.get("company", symbol)))
        blocks.append(
            f"\n<b>{symbol} · {company}</b>\n"
            f"Strategy: <code>{html.escape(str(item.get('strategy', '')))}</code>\n"
            f"Entry reference: <code>₹{float(item.get('entry', 0)):.2f}</code>\n"
            f"Stop reference: <code>₹{float(item.get('stop', 0)):.2f}</code>\n"
            f"Exit: <code>₹{float(item.get('exit', 0)):.2f}</code> · "
            f"Result: <b>{html.escape(str(item.get('outcome', '')))}</b>\n"
            f"Return: <code>{float(item.get('return_pct', 0)):.2f}%</code>"
        )
    if errors:
        blocks.append("\n⚠️ Some symbols could not be tested: " + html.escape(", ".join(str(x) for x in errors[:8])))
    blocks.append("\n⚠️ Historical research only. No orders placed. Results exclude brokerage, taxes and slippage.")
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
    sent = 0
    for message in messages:
        _post_telegram(
            url, token,
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
        )
        sent += 1
    return {"messages_sent": sent, "matches": len(results)}



def send_bullish_reversal_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    relative_volume = payload.get("relative_breakout_volume")
    volume_text = f"{float(relative_volume):.2f}x" if relative_volume is not None else "Unavailable"
    factors = payload.get("quality_factors", {})
    message = (
        "🟢 <b>STRATEGY 3 · PRICE ACTION REVERSAL BUY</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"📈 <b>09:15–09:30 gain:</b> <code>{float(payload['eligibility_candle_gain_pct']):.2f}%</code>\n"
        f"📉 <b>Support rejection:</b> <code>₹{float(payload['support_level']):.2f}</code> · low ₹{float(payload['rejection_low']):.2f}\n"
        f"🔄 <b>Structure shift:</b> close ₹{float(payload['structure_shift_close']):.2f} above prior swing ₹{float(payload['breakout_level']):.2f}\n"
        f"🔁 <b>Retest hold:</b> low ₹{float(payload['retest_low']):.2f} · close ₹{float(payload['retest_close']):.2f}\n"
        f"⭐ <b>Price-action quality:</b> <code>{int(payload.get('quality_score', 0))}/{int(payload.get('quality_max_score', 6))} · {html.escape(str(payload.get('quality_label', 'EARLY')))}</code>\n"
        f"🧭 <b>Confirmed:</b> bearish structure {('✓' if factors.get('bearish_structure') else '—')} · support rejection {('✓' if factors.get('support_rejection') else '—')} · bullish structure shift {('✓' if factors.get('bullish_structure_shift') else '—')} · retest hold {('✓' if factors.get('breakout_retest_hold') else '—')}\n"
        f"📦 <b>Retest relative volume:</b> <code>{volume_text}</code>\n"
        f"💰 <b>BUY reference:</b> <code>₹{float(payload['entry_level']):.2f}</code>\n"
        f"🛑 <b>Invalidation reference:</b> <code>₹{float(payload['invalidation_level']):.2f}</code>\n"
        f"🎯 <b>Illustrative 2R target:</b> <code>₹{float(payload['target_2r_reference']):.2f}</code>\n"
        f"🕒 <b>Retest confirmation:</b> <code>{html.escape(str(payload['confirmation_candle_time']))}</code>\n\n"
        "⚠️ <b>Research alert only:</b> no order is placed. Confirm price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})



def send_market_replay_buy_alert(alert):
    import html

    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(alert.get("company", symbol)))
    strategy = html.escape(str(alert.get("strategy", "")))
    details = html.escape(str(alert.get("details", "")))
    trade_date = html.escape(str(alert.get("trade_date", "")))
    signal_time = html.escape(str(alert.get("signal_time", "")))
    message = (
        "🧪 <b>TEST · HISTORICAL MARKET REPLAY BUY ALERT</b>\n\n"
        f"📅 <b>Historical session:</b> <code>{trade_date}</code>\n"
        f"🕒 <b>Simulated signal time:</b> <code>{signal_time} IST</code>\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"🎯 <b>Strategy:</b> <code>{strategy}</code>\n"
        f"💰 <b>Entry reference:</b> <code>₹{float(alert.get('entry', 0)):.2f}</code>\n"
        f"🛑 <b>Stop reference:</b> <code>₹{float(alert.get('stop', 0)):.2f}</code>\n"
        f"🏁 <b>Illustrative 2R target:</b> <code>₹{float(alert.get('target', 0)):.2f}</code>\n\n"
        f"🧠 <b>Signal details:</b> {details}\n\n"
        "⚠️ <b>HISTORICAL TEST ONLY</b> · This is not a live signal. No broker order or paper trade was created. Please verify manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_box_range_breakout_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    message = (
        "🟢 <b>STRATEGY 4 · BOX RANGE BREAKOUT + RETEST BUY</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"📈 <b>09:15–09:30 gain:</b> <code>{float(payload.get('eligibility_candle_gain_pct', 0)):.2f}%</code>\n"
        f"📦 <b>Consolidation box:</b> <code>₹{float(payload['box_low']):.2f} – ₹{float(payload['box_high']):.2f}</code>\n"
        f"🧱 <b>Box structure:</b> <code>{int(payload['box_candles'])} candles</code> · upper touches <code>{int(payload['upper_touches'])}</code> · lower touches <code>{int(payload['lower_touches'])}</code>\n"
        f"🚀 <b>Breakout close:</b> <code>₹{float(payload['breakout_close']):.2f}</code> at <code>{html.escape(str(payload['breakout_time']))}</code>\n"
        f"🔁 <b>Bullish retest:</b> low <code>₹{float(payload['retest_low']):.2f}</code> · close <code>₹{float(payload['entry_price']):.2f}</code>\n"
        f"💰 <b>BUY reference:</b> <code>₹{float(payload['entry_price']):.2f}</code>\n"
        f"🛑 <b>Invalidation:</b> <code>₹{float(payload['stop_price']):.2f}</code>\n"
        f"🎯 <b>Illustrative 2R target:</b> <code>₹{float(payload['target_2r_reference']):.2f}</code>\n"
        f"🕒 <b>Confirmed:</b> <code>{html.escape(str(payload['signal_time']))}</code>\n\n"
        "⚠️ <b>Research alert only:</b> no order is placed. Confirm live price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_oxion_reversal_alert(alert):
    import html
    payload = alert.get("payload", {})
    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    evidence = ", ".join(html.escape(str(x)[11:16] if "T" in str(x) else str(x)) for x in payload.get("evidence_candle_times", [])[:6])
    message = (
        "🧠 <b>AI · BULLISH BUY-THE-PULLBACK</b>\n"
        "📊 <b>Timeframe confluence:</b> 1H trend → 15M reversal/pullback → 5M trigger\n\n"
        f"📌 <b>Selected stock:</b> <code>{symbol}</code> · {company}\n"
        f"🎯 <b>Opening gain:</b> <code>{float(payload.get('gain_pct', 0)):.2f}%</code> (09:15–09:30 · eligible 3%–9%)\n"
        f"🔎 <b>Setup:</b> {html.escape(str(payload.get('reversal_type', 'Bullish pullback')))}\n"
        f"🧠 <b>AI confidence:</b> <code>{int(payload.get('confidence', 0))}%</code>\n"
        f"📈 <b>Bullish structure:</b> {html.escape(str(payload.get('trend_structure', 'Not specified'))[:250])}\n"
        f"↘️ <b>Pullback zone:</b> {html.escape(str(payload.get('pullback_zone', 'Not specified'))[:250])}\n"
        f"✅ <b>Trigger:</b> {html.escape(str(payload.get('trigger_evidence', 'Not specified'))[:250])}\n"
        f"🕯️ <b>5M trigger candle:</b> <code>{html.escape(str(payload.get('reversal_candle_time', '')))}</code>\n"
        f"📚 <b>Evidence candles:</b> <code>{evidence}</code>\n\n"
        f"💰 <b>BUY reference:</b> <code>₹{float(payload.get('entry_price', 0)):.2f}</code>\n"
        f"🛑 <b>Stop loss:</b> <code>₹{float(payload.get('stop_loss', 0)):.2f}</code>\n"
        f"🎯 <b>Target 1:</b> <code>₹{float(payload.get('target_1', 0)):.2f}</code>\n"
        f"🎯 <b>Target 2:</b> <code>₹{float(payload.get('target_2', 0)):.2f}</code>\n"
        f"📈 <b>Latest close:</b> <code>₹{float(payload.get('latest_close', 0)):.2f}</code>\n\n"
        f"<b>Why:</b> {html.escape(str(payload.get('rationale', ''))[:900])}\n"
        f"<b>Invalidation:</b> {html.escape(str(payload.get('invalidation', ''))[:350])}\n\n"
        "⚠️ AI-assisted research alert only. Verify price, liquidity and risk manually. No order is placed."
    )
    result = _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})
    delivered = result.get("result", {})
    delivered_chat_id = delivered.get("chat", {}).get("id")
    message_id = delivered.get("message_id")
    if delivered_chat_id is None or message_id is None:
        raise RuntimeError("Telegram did not return a verifiable chat ID and message ID for the OxionAI alert.")
    if str(delivered_chat_id) != str(chat_id):
        raise RuntimeError("Telegram delivered the OxionAI alert to a different chat than the configured destination.")
    return result



def send_opening_candle_breakout_alert(alert):
    import html
    payload = alert.get("payload", {})
    timeframe = html.escape(str(alert.get("timeframe", payload.get("timeframe", ""))).upper())
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    breakout_time = html.escape(str(payload.get("breakout_candle_time", alert.get("candle_time", ""))))
    opening_end = html.escape(str(payload.get("opening_candle_end", "")))
    message = (
        f"🟢 <b>STRATEGY 5 · {timeframe} OPENING BREAKOUT BUY</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"🕯️ <b>Opening candle:</b> <code>09:15–{opening_end[11:16]}</code> IST\n"
        f"🔵 <b>Opening breakout level ({html.escape(str(payload.get('breakout_level_type', 'high')))}):</b> <code>₹{float(payload.get('breakout_level', payload.get('opening_high', 0))):.2f}</code>\n"
        f"🔵 <b>Opening low / invalidation:</b> <code>₹{float(payload.get('opening_low', 0)):.2f}</code>\n"
        f"✅ <b>Breakout candle close:</b> <code>₹{float(payload.get('breakout_close', 0)):.2f}</code>\n"
        f"🕒 <b>Confirmed candle:</b> <code>{breakout_time}</code> IST\n"
        f"💰 <b>BUY reference:</b> <code>₹{float(payload.get('entry_price', 0)):.2f}</code>\n"
        f"🛑 <b>Stop reference:</b> <code>₹{float(payload.get('stop_price', 0)):.2f}</code>\n\n"
        "BUY condition: a completed 5-minute candle closed strictly above the first 15-minute candle close. "
        "The 15-minute setup uses the opening close; the separate 1-hour setup continues to use its opening high.\n"
        "⚠️ Research alert only. No broker order is placed; confirm price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_opening_5m_close_break_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    candle_time = html.escape(str(payload.get("confirmation_candle", "")))
    reference_tf = html.escape(str(payload.get("reference_timeframe", "15m")))
    first_close = payload.get("first_reference_close", payload.get("first_15m_close", 0))
    message = (
        f"🟢 <b>5M CLOSE ABOVE FIRST {reference_tf.upper()} CLOSE · BUY ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {html.escape(str(payload.get('company', symbol)))}\n"
        f"🕯️ <b>First {reference_tf} candle close:</b> <code>₹{float(first_close or 0):.2f}</code>\n"
        f"✅ <b>Completed 5m candle close:</b> <code>₹{float(payload.get('confirmation_close') or 0):.2f}</code>\n"
        f"🕒 <b>Confirmation candle:</b> <code>{candle_time}</code> IST\n\n"
        f"BUY condition: a completed 5-minute candle closed strictly above the first {reference_tf} candle close. "
        "A wick crossing without a 5-minute close above the level does not qualify.\n"
        "⚠️ Research alert only. No broker order is placed; verify live price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_opening_15m_close_break_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    candle_time = html.escape(str(payload.get("confirmation_candle", "")))
    candle_number = int(payload.get("confirmation_candle_number", 0) or 0)
    message = (
        "🟢 <b>15M OPENING-CLOSE BUY ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code>\n"
        f"🕯️ <b>First 15m close:</b> <code>₹{float(payload.get('first_close') or 0):.2f}</code>\n"
        f"✅ <b>Confirmation:</b> Candle {candle_number} closed above the first candle close\n"
        f"💰 <b>Confirmation close:</b> <code>₹{float(payload.get('confirmation_close') or 0):.2f}</code>\n"
        f"🕒 <b>Completed candle:</b> <code>{candle_time}</code>\n\n"
        "⚠️ Research alert only. This is a close-based confirmation, not an order; verify live price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_intraday_15m_gain_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    payload = alert.get("payload", {})
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(payload.get("company", symbol)))
    timeframe = html.escape(str(alert.get("timeframe") or payload.get("timeframe") or "15m").upper())
    mode = "Open-to-Close" if payload.get("gain_mode") == "open_close" else "Low-to-High"
    message = (
        f"🟢 <b>INTRADAY {timeframe} GAIN AGENT · BUY WATCH ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"📈 <b>{timeframe} candle gain:</b> <code>{float(payload.get('gain_pct', 0)):.2f}%</code>\n"
        f"🎚️ <b>Configured range:</b> <code>{float(payload.get('minimum_gain_pct', 0)):.2f}%–{float(payload.get('maximum_gain_pct', 0)):.2f}%</code>\n"
        f"🧮 <b>Calculation:</b> <code>{mode}</code>\n"
        f"🕯️ <b>Completed candle:</b> <code>{html.escape(str(payload.get('candle_start', '')))} – {html.escape(str(payload.get('candle_end', '')))}</code> IST\n"
        f"💹 <b>O / H / L / C:</b> <code>{float(payload.get('open', 0)):.2f} / {float(payload.get('high', 0)):.2f} / {float(payload.get('low', 0)):.2f} / {float(payload.get('close', 0)):.2f}</code>\n"
        f"📡 <b>Source:</b> <code>{html.escape(str(payload.get('data_source', 'Yahoo Finance')))}</code>\n"
        f"🕒 <b>Confirmed:</b> <code>{html.escape(str(payload.get('confirmed_at', '')))}</code>\n\n"
        "⚠️ Research alert only. A gain-range match is not an independently confirmed entry or a guaranteed buy signal; no order is placed."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})



def send_three_candle_pattern_alert(alert):
    import html
    from datetime import timedelta
    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(alert.get("company", symbol)))
    timeframe = str(alert.get("timeframe", "15m"))
    label = {"5m": "5 MINUTES", "15m": "15 MINUTES", "1h": "1 HOUR"}.get(timeframe, timeframe.upper())
    signal_time = alert.get("signal_time")
    minutes = {"5m": 5, "15m": 15, "1h": 60}.get(timeframe, 15)
    signal_end = signal_time + timedelta(minutes=minutes) if signal_time is not None else alert.get("signal_end")
    signal_text = html.escape(str(signal_end or signal_time))
    first, second, third = (alert.get(k, {}) for k in ("first_candle", "second_candle", "third_candle"))
    count = int(alert.get("manipulation_count", 2) or 2)
    message = (
        f"🟢 <b>BULLISH MANIPULATION {label} PATTERN · BUY ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"🕯️ <b>Pattern:</b> Strong buyer impulse → {count} controlled manipulation candles\n"
        f"1️⃣ <b>Impulse:</b> O ₹{float(first.get('open', 0)):.2f} · C ₹{float(first.get('close', 0)):.2f}\n"
        f"2️⃣ <b>Phase candle 1:</b> O ₹{float(second.get('open', 0)):.2f} · C ₹{float(second.get('close', 0)):.2f}\n"
        f"3️⃣ <b>Phase candle 2:</b> O ₹{float(third.get('open', 0)):.2f} · C ₹{float(third.get('close', 0)):.2f}\n"
        f"💰 <b>Latest phase close:</b> <code>₹{float(alert.get('entry_reference', 0)):.2f}</code>\n"
        f"📈 <b>Manipulation high:</b> <code>₹{float(alert.get('breakout_level', 0)):.2f}</code>\n"
        f"🛑 <b>Manipulation low:</b> <code>₹{float(alert.get('stop_reference', 0)):.2f}</code>\n"
        f"🕒 <b>Last phase candle completed:</b> <code>{signal_text}</code> IST\n\n"
        "The phase may contain two or more completed candles of either colour. "
        "This is a pattern-formation alert, not a confirmed breakout or broker order.\n"
        "⚠️ Research alert only. Verify live price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})


def send_market_fall_breakout_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(alert.get("company", symbol)))
    timeframe = html.escape(str(alert.get("timeframe", "")).upper())
    phase = alert.get("manipulation_candles", [])
    message = (
        "🟢 <b>MARKET FALL → MANIPULATION → BULLISH BREAKOUT</b>\\n\\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\\n"
        f"⏱️ <b>Timeframe:</b> <code>{timeframe}</code>\\n"
        f"📉 <b>Fall candle:</b> O ₹{float(alert.get('fall_candle', {}).get('open', 0)):.2f} · C ₹{float(alert.get('fall_candle', {}).get('close', 0)):.2f}\\n"
        f"🧩 <b>Manipulation candles:</b> <code>{len(phase)}</code>\\n"
        f"📦 <b>Manipulation range:</b> ₹{float(alert.get('manipulation_low', 0)):.2f} – ₹{float(alert.get('manipulation_high', 0)):.2f}\\n"
        f"✅ <b>Breakout candle close:</b> <code>₹{float(alert.get('close', 0)):.2f}</code>\\n"
        f"🕒 <b>Confirmed:</b> <code>{html.escape(str(alert.get('signal_time', '')))}</code> IST\\n\\n"
        "BUY condition: the completed candle closed strictly above the manipulation high. A wick-only break does not qualify. "
        "A completed close below the manipulation low invalidates the setup.\\n"
        "⚠️ Research alert only. No broker order is placed; verify price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})
