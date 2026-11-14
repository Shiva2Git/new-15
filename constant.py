import base64
import binascii
import os
import re

import streamlit as st


def _root_secret(key):
    try:
        value = st.secrets.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    except Exception:
        pass
    return None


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


def _first_value(*values):
    for value in values:
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _decode_telegram_token(value, explicitly_base64=False):
    if not value:
        return None
    candidate = str(value).strip()
    decoded = None
    try:
        padded = candidate + ("=" * (-len(candidate) % 4))
        raw = base64.b64decode(padded, altchars=b"-_", validate=True)
        decoded = raw.decode("utf-8").strip()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        decoded = None

    token_pattern = r"\d+:[A-Za-z0-9_-]+"
    if explicitly_base64:
        if not decoded or not re.fullmatch(token_pattern, decoded):
            raise RuntimeError(
                "The configured Telegram Base64 token could not be decoded. "
                "Check that it is the Base64 encoding of your Telegram bot token."
            )
        candidate = decoded
    elif decoded and re.fullmatch(token_pattern, decoded):
        candidate = decoded

    if not re.fullmatch(token_pattern, candidate):
        raise RuntimeError(
            "Telegram bot token format is invalid. Check TELEGRAM_BOT_TOKEN "
            "or [telegram].bot_token_base64 in Streamlit Secrets."
        )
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
    nested_encoded = _first_value(
        get_secret("telegram", "bot_token_base64"),
        get_secret("telegram", "api_key_base64"),
    )
    root_token = _first_value(
        _root_secret("TELEGRAM_BOT_TOKEN"),
        os.getenv("TELEGRAM_BOT_TOKEN"),
        _root_secret("TELEGRAM_API_KEY"),
        os.getenv("TELEGRAM_API_KEY"),
    )
    nested_token = _first_value(
        get_secret("telegram", "bot_token"),
        get_secret("telegram", "api_key"),
    )

    if nested_encoded:
        bot_token = _decode_telegram_token(nested_encoded, explicitly_base64=True)
    else:
        token_value = _first_value(root_token, nested_token)
        bot_token = _decode_telegram_token(token_value) if token_value else None

    chat_id = _first_value(
        _root_secret("TELEGRAM_CHAT_ID"),
        os.getenv("TELEGRAM_CHAT_ID"),
        get_secret("telegram", "chat_id"),
    )
    credentials = {"bot_token": bot_token, "chat_id": chat_id}
    missing = [key for key, value in credentials.items() if not value]
    if required and missing:
        raise RuntimeError(
            "Telegram credentials are missing. This app accepts the same flat "
            "Streamlit Secrets as Kite: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. "
            "It also accepts [telegram].bot_token_base64 and [telegram].chat_id."
        )
    return credentials


def get_telegram_configuration_error():
    try:
        credentials = get_telegram_credentials(required=True)
        return None if credentials["bot_token"] and credentials["chat_id"] else "Telegram token or chat ID is empty."
    except RuntimeError as exc:
        return str(exc)


def angelone_configured():
    return not any(not value for value in get_angelone_credentials().values())


def telegram_configured():
    return get_telegram_configuration_error() is None
