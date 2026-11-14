import requests

from constant import get_telegram_credentials


def _telegram_api(method):
    credentials = get_telegram_credentials(required=True)
    return (
        f"https://api.telegram.org/bot{credentials['bot_token']}/{method}",
        credentials["chat_id"],
    )


def send_telegram_test_message():
    url, chat_id = _telegram_api("sendMessage")
    response = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": "✅ <b>New-15 Telegram test successful</b>\nYour Telegram bot credentials and chat ID are working.",
            "parse_mode": "HTML",
        },
        timeout=20,
    )
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(result.get("description", "Telegram rejected the test message."))
    return result


def send_fib_alert_photo(image_bytes, caption):
    url, chat_id = _telegram_api("sendPhoto")
    response = requests.post(
        url,
        data={"chat_id": chat_id, "caption": caption},
        files={"photo": ("nse_fib_sweep.png", image_bytes, "image/png")},
        timeout=35,
    )
    response.raise_for_status()
    result = response.json()
    if result.get("ok") is not True:
        raise RuntimeError(result.get("description", "Telegram rejected the photo."))
    return result
