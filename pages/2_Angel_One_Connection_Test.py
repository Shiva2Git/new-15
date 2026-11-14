import streamlit as st
from datetime import datetime
from zoneinfo import ZoneInfo

from constant import get_angelone_credentials
from angelone_provider import get_angelone_client, get_nse_eq_token_map, get_15m_candles

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(
    page_title="Angel One Connection Test",
    page_icon="🔌",
    layout="wide",
)

st.title("🔌 Angel One Connection Test")
st.caption("Diagnose Streamlit Secrets, SmartAPI login, instrument lookup, and live historical candle access.")

st.info(
    "This page only tests your Angel One data connection. It does not place orders "
    "or access your trading positions."
)

st.subheader("1. Credential detection")

credential_labels = {
    "api_key": "DATA_APP_KEY",
    "client_code": "DATA_USER_ID",
    "pin": "DATA_LOGIN_PIN",
    "totp_secret": "DATA_OTP_SEED",
}

try:
    credentials = get_angelone_credentials()
    cols = st.columns(4)
    missing = []
    for col, (key, label) in zip(cols, credential_labels.items()):
        present = bool(credentials.get(key))
        col.metric(label, "Detected" if present else "Missing")
        if not present:
            missing.append(label)

    if missing:
        st.error("Missing credential keys: " + ", ".join(missing))
        st.markdown(
            "Add these exact names as root-level entries in Streamlit Cloud → "
            "App → Settings → Secrets. Values must be plain text, not Base64."
        )
        st.code(
            'DATA_APP_KEY = "your_api_key"\n'
            'DATA_USER_ID = "your_client_code"\n'
            'DATA_LOGIN_PIN = "your_pin"\n'
            'DATA_OTP_SEED = "your_totp_secret"',
            language="toml",
        )
    else:
        st.success("All four Angel One credential values were detected. Values are hidden.")
except Exception as exc:
    credentials = {}
    st.error(f"Could not read Streamlit Secrets: {exc}")

st.divider()
st.subheader("2. SmartAPI login test")
st.write("Click below to generate a current TOTP and attempt a real Angel One login.")

if st.button("🔐 Test Angel One Login", type="primary", use_container_width=True):
    try:
        client = get_angelone_client()
        st.session_state["angelone_connection_test_passed"] = True
        st.success("SmartAPI login successful. Angel One accepted the credentials and TOTP.")
    except Exception as exc:
        st.session_state["angelone_connection_test_passed"] = False
        st.error(f"SmartAPI login failed: {type(exc).__name__}: {exc}")
        st.caption(
            "If all four keys show Detected, verify the API key, client code, login PIN, "
            "TOTP secret, and that the Angel One account/API access is active."
        )

st.divider()
st.subheader("3. NSE market-data test")
st.write(
    "After a successful login, test the instrument master and request today's "
    "15-minute RELIANCE candles. This is a read-only historical-data request."
)

if st.button("📊 Fetch RELIANCE 15-minute candles", use_container_width=True):
    try:
        with st.spinner("Logging in and resolving the NSE instrument token..."):
            client = get_angelone_client()
            token_map = get_nse_eq_token_map(["RELIANCE"])
        token = token_map.get("RELIANCE")
        if not token:
            st.error("Login succeeded, but RELIANCE was not found in the NSE EQ instrument master.")
        else:
            with st.spinner("Requesting 15-minute candles from Angel One..."):
                rows = get_15m_candles("RELIANCE", token, datetime.now(IST).date())
            if not rows:
                st.warning(
                    "Angel One login and instrument lookup succeeded, but no candles were returned "
                    "for today. This can happen before the market opens, on a market holiday, "
                    "or when the selected date has no trading data."
                )
            else:
                import pandas as pd

                frame = pd.DataFrame(
                    rows,
                    columns=["Time", "Open", "High", "Low", "Close", "Volume"],
                )
                st.success(f"Market-data request successful: received {len(frame)} candles.")
                st.dataframe(frame.tail(20), use_container_width=True, hide_index=True)
    except Exception as exc:
        st.error(f"Market-data test failed: {type(exc).__name__}: {exc}")

st.divider()
st.caption(
    "Security: this diagnostic page never prints or logs your API key, PIN, client code, "
    "or TOTP secret. It performs no buy/sell action."
)
