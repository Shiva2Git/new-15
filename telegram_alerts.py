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
                "🕯️ <b>Timeframe:</b> Selected Global Settings timeframe\n"
                "📊 <b>Alerts:</b> Telegram connection test"
            ),
            "parse_mode": "HTML",
        },
    )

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

