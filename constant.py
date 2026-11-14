import os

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
    credentials = {
        "bot_token": get_secret("telegram", "bot_token", "TELEGRAM_BOT_TOKEN"),
        "chat_id": get_secret("telegram", "chat_id", "TELEGRAM_CHAT_ID"),
    }
    missing = [key for key, value in credentials.items() if not value]
    if required and missing:
        raise RuntimeError(
            "Telegram credentials are missing. Configure these keys under "
            "[telegram] in Streamlit Secrets: " + ", ".join(missing)
        )
    return credentials


def angelone_configured():
    return not any(not value for value in get_angelone_credentials().values())


def telegram_configured():
    return not any(not value for value in get_telegram_credentials().values())
