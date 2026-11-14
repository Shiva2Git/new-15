import base64
import binascii
import os
import re

import streamlit as st


def get_secret(section, key, env_name=None, default=None):
    env_value = os.getenv(env_name) if env_name else None
    if env_value:
        return env_value
    try:
        section_values = st.secrets.get(section, {})
        value = section_values.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    except Exception:
        pass
    return default


def _decode_telegram_token(value, explicitly_base64=False):
    if not value:
        return value
    candidate = value.strip()
    should_decode = explicitly_base64
    if not should_decode:
        try:
            decoded = base64.b64decode(candidate, validate=True).decode("utf-8").strip()
            should_decode = bool(re.fullmatch(r"\d+:[A-Za-z0-9_-]+", decoded))
            if should_decode:
                candidate = decoded
        except (binascii.Error, UnicodeDecodeError, ValueError):
            pass
    else:
        try:
            candidate = base64.b64decode(candidate, validate=True).decode("utf-8").strip()
        except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
            raise RuntimeError("The Telegram Base64 token is not valid Base64 text.") from exc
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", candidate):
        raise RuntimeError("Telegram bot token format is invalid. Check the configured token secret.")
    return candidate


def get_angelone_credentials(required=False):
    credentials = {
        "api_key": get_secret("angelone", "api_key", "ANGELONE_API_KEY"),
        "client_code": get_secret("angelone", "client_code", "ANGELONE_CLIENT_CODE"),
        "pin": get_secret("angelone", "pin", "ANGELONE_PIN"),
        "totp_secret": get_secret("angelone", "totp_secret", "ANGELONE_TOTP_SECRET"),
    }
    missing = [key for key, value in credentials.items() if not value]
    if required and missing:
        raise RuntimeError(
            "Angel One credentials are missing. Configure these keys under "
            "[angelone] in Streamlit Secrets: " + ", ".join(missing)
        )
    return credentials


def get_telegram_credentials(required=False):
    encoded_token = (
        get_secret("telegram", "bot_token_base64", "TELEGRAM_BOT_TOKEN_BASE64")
        or get_secret("telegram", "api_key_base64", "TELEGRAM_API_KEY_BASE64")
    )
    if encoded_token:
        bot_token = _decode_telegram_token(encoded_token, explicitly_base64=True)
    else:
        token_value = (
            get_secret("telegram", "bot_token", "TELEGRAM_BOT_TOKEN")
            or get_secret("telegram", "api_key", "TELEGRAM_API_KEY")
        )
        bot_token = _decode_telegram_token(token_value) if token_value else None

    chat_id = get_secret("telegram", "chat_id", "TELEGRAM_CHAT_ID")
    credentials = {"bot_token": bot_token, "chat_id": chat_id}
    missing = [key for key, value in credentials.items() if not value]
    if required and missing:
        raise RuntimeError(
            "Telegram credentials are missing. Configure [telegram].bot_token_base64 "
            "(Base64 encoded token) or [telegram].bot_token, plus [telegram].chat_id."
        )
    return credentials


def angelone_configured():
    return not any(not value for value in get_angelone_credentials().values())


def telegram_configured():
    try:
        return not any(not value for value in get_telegram_credentials().values())
    except RuntimeError:
        return False
