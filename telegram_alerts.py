import os

import requests

def _setting(section, key, env_name):
    value = os.getenv(env_name)
    if value:
        return value
    try:
        import streamlit as st
        return st.secrets[section][key]
    except Exception:
        return None

def send_fib_alert_photo(image_bytes, caption):
    bot_token = _setting("telegram", "bot_token", "TELEGRAM_BOT_TOKEN")
    chat_id = _setting("telegram", "chat_id", "TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        raise RuntimeError("Telegram bot_token and chat_id are not configured.")
    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    response = requests.post(
        url,
        data={"chat_id": chat_id, "caption": caption},
        files={"photo": ("nse_fib_sweep.png", image_bytes, "image/png")},
        timeout=35
    )
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(result.get("description", "Telegram rejected the photo."))
    return result
