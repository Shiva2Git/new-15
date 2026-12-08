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
                "📊 <b>Alerts:</b> Telegram connection test"
            ),
            "parse_mode": "HTML",
        },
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


def send_gapup_5m_pattern_alert(alert):
    import html
    url, chat_id, token = _telegram_api("sendMessage")
    symbol = html.escape(str(alert.get("symbol", "")))
    company = html.escape(str(alert.get("company", symbol)))
    candles = alert.get("candles", [])
    candle_labels = ["09:15–09:20", "09:20–09:25"]
    lines = []
    for index, candle in enumerate(candles[:2]):
        label = candle_labels[index] if index < len(candle_labels) else f"Candle {index + 1}"
        lines.append(
            f"🕯️ <b>{label}:</b> O ₹{float(candle['open']):.2f} · "
            f"H ₹{float(candle['high']):.2f} · L ₹{float(candle['low']):.2f} · "
            f"C ₹{float(candle['close']):.2f} · No lower wick"
        )
    message = (
        "🟢 <b>GAP-UP TWO-CANDLE 5-MINUTE BUY ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"📈 <b>Opening gap-up:</b> <code>{float(alert['gap_pct']):.2f}%</code>\n"
        f"💹 <b>Previous close:</b> <code>₹{float(alert['previous_close']):.2f}</code>\n"
        f"🚀 <b>First 5m open:</b> <code>₹{float(alert['gap_open']):.2f}</code>\n"
        "🧩 <b>Pattern:</b> Two bullish 5m candles, both with no meaningful lower wick; second candle closes above first\n\n"
        + "\n".join(lines)
        + f"\n\n🕒 <b>Confirmed:</b> <code>{html.escape(str(alert['signal_time']))}</code> IST\n"
        "⚠️ Research alert only. No broker order is placed; verify live price, liquidity and risk manually."
    )
    return _post_telegram(url, token, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"})




def send_pattern_alert(match):
    import html

    url, chat_id, token = _telegram_api("sendMessage")
    timeframe = str(match.get("timeframe", "15m")).lower()
    timeframe_names = {"5m": "5-MINUTE", "15m": "15-MINUTE", "1h": "1-HOUR", "1d": "DAILY"}
    timeframe_label = timeframe_names.get(timeframe, timeframe.upper())
    symbol = html.escape(str(match.get("symbol", "")))
    company = html.escape(str(match.get("company", "")))
    directions = match.get("candle_directions", [])
    direction_text = " / ".join(str(x).upper() for x in directions)
    candles = match.get("candles", [])
    candle_lines = []
    for index, candle in enumerate(candles, start=1):
        candle_lines.append(
            f"<b>Candle {index}:</b> O ₹{float(candle['open']):.2f} · "
            f"H ₹{float(candle['high']):.2f} · L ₹{float(candle['low']):.2f} · "
            f"C ₹{float(candle['close']):.2f} · Vol {int(candle.get('volume', 0)):,}"
        )
    message = (
        f"🟢 <b>{timeframe_label} BULLISH PATTERN MATCH</b>\\n\\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\\n"
        f"💰 <b>Third candle close:</b> <code>₹{float(match['price']):.2f}</code>\\n"
        f"📦 <b>Third candle volume:</b> <code>{int(match['volume']):,}</code>\\n"
        f"🕯️ <b>Directions:</b> <code>{html.escape(direction_text)}</code>\\n"
        f"🕒 <b>Signal candle:</b> <code>{html.escape(str(match.get('signal_time', '')))}</code>\\n\\n"
        + "\\n".join(candle_lines)
        + "\\n\\n⚠️ Research alert only. Verify live market conditions before trading."
    )
    return _post_telegram(
        url, token,
        json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
    )


def send_pattern_breakout_buy_alert(match):
    import html

    url, chat_id, token = _telegram_api("sendMessage")
    timeframe = str(match.get("timeframe", "15m")).lower()
    timeframe_names = {
        "5m": "5-MINUTE",
        "15m": "15-MINUTE",
        "1h": "1-HOUR",
        "1d": "DAILY",
    }
    timeframe_label = timeframe_names.get(timeframe, timeframe.upper())
    symbol = html.escape(str(match.get("symbol", "")))
    company = html.escape(str(match.get("company", "")))
    combination = int(match.get("combination", match.get("impulse_count", 1)))
    consolidation_count = int(match.get("consolidation_count", 0))
    message = (
        f"🚀 <b>{timeframe_label} BULLISH BREAKOUT BUY ALERT</b>\n\n"
        f"📌 <b>Stock:</b> <code>{symbol}</code> · {company}\n"
        f"🧩 <b>Combination:</b> <code>{combination}</code> · "
        f"{combination} bullish impulse candle(s)\n"
        f"📦 <b>Consolidation:</b> <code>{consolidation_count}</code> candle(s)\n"
        f"📍 <b>First bullish candle close:</b> <code>₹{float(match['reference_price']):.2f}</code>\n"
        f"🚀 <b>Breakout candle close:</b> <code>₹{float(match['price']):.2f}</code>\n"
        f"📊 <b>Breakout candle volume:</b> <code>{int(match.get('volume', 0)):,}</code>\n"
        f"🕒 <b>Breakout confirmed:</b> <code>{html.escape(str(match.get('signal_time', '')))}</code> IST\n\n"
        "✅ Completed candle closed above the first bullish candle's close after 1–5 smaller-body consolidation candles.\n"
        "⚠️ Research alert only. No broker order is placed; verify live price, liquidity and risk manually."
    )
    return _post_telegram(
        url, token,
        json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
    )
