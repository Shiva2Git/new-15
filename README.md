# NEW-15 · 15-Minute Bullish Pattern Scanner

A Streamlit research scanner for NSE EQ stocks. The active detector is the three-candle bullish impulse-and-pause pattern.

## Active scanner

- Reads the stock universe from `nifty.csv` and includes rows whose `SERIES` is `EQ`.
- Uses completed 15-minute candles only.
- Evaluates the latest three completed candles for the selected trading date.
- Candle 1 must be bullish, with a strong body and short upper/lower wicks.
- Candles 2 and 3 must both have small bodies and short upper/lower wicks. Either may be bullish or bearish.
- Applies a price filter of ₹150–₹3,000 and requires the third candle's volume to be greater than 20,000.
- Global Settings controls the body/wick proportion thresholds.
- Dashboard displays matches, candle directions, OHLCV details, a chart, CSV export, and optional manual Telegram alerts.

## Run

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Data and limits

Yahoo Finance supplies the 15-minute intraday candles. Its intraday history is limited, so the date picker restricts rescans to the available recent window. A scan only evaluates completed candles; an in-progress 15-minute candle is excluded.

## Alerts and risk

Telegram alerts are sent only when the user presses the dashboard alert button. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Secrets

Configure Telegram credentials through Streamlit Secrets. Never commit real API keys, bot tokens, PINs, TOTP seeds or other confidential values.
