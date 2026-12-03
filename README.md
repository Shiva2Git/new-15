# NEW-15 NSE Dashboard

A Streamlit application for Nifty 500 EQ stock scanning, market-data research, AI-assisted analysis, replay, local model experiments, Telegram notifications and supporting monitoring tools.

## Core stock scanner

- Loads the local Nifty 500 universe and includes only EQ-series stocks.
- Uses Yahoo Finance for the opening-momentum scan and stores qualifying stocks in SQLite.
- Opening-stock eligibility is configurable in **Global Settings**: minimum and maximum opening-candle gain, plus minimum opening 15-minute volume.
- The main dashboard displays scanner eligibility settings and application runtime status.

## Independent analysis tools

The repository retains independent market-analysis and research features that are not the removed strategy engines, including three-agent intelligence, AI reversal research, historical market replay, the local model lab, order-book monitoring components, and Telegram notifications.

These tools are research and alerting features. The application does not place broker orders.

## Configuration

Add broker, Telegram, and model credentials through Streamlit Secrets. Never commit real API keys, tokens, PINs, TOTP seeds, or other confidential values.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Reliability and limitations

Scheduled tasks run inside the Streamlit Python process. Hosted-app sleep or restarts can interrupt monitoring. Market-data provider throttling, session expiry, missing candles, network failures, and model-provider availability can cause missed updates. Validate research signals independently before making trading decisions.
