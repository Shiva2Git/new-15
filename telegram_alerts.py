import requests

from constant import get_telegram_credentials

def send_fib_alert_photo(image_bytes, caption):
    credentials = get_telegram_credentials(required=True)
    bot_token = credentials["bot_token"]
    chat_id = credentials["chat_id"]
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
