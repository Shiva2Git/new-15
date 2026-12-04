# NEW-15 · 15-Minute Bullish Pattern Scanner

A Streamlit research scanner for NSE EQ stocks. The detector checks the latest three completed 15-minute candles.

## Active scanner

- Reads the stock universe from nifty.csv and includes rows whose SERIES is EQ.
- Uses completed 15-minute candles only; an in-progress candle is never evaluated.
- Checks each rolling sequence of three completed 15-minute candles during the selected trading date and keeps the latest valid match per stock.
- Candle 1 must be bullish (close greater than open).
- Candle 2 and Candle 3 may each be bullish or bearish; their colours do not need to be different.
- Each of Candles 2 and 3 must have a real body smaller than Candle 1's real body.
- No Fibonacci retracement, wick-size, candle-colour-alternation, or separate body-to-range filters apply.
- Applies a price filter of ₹150–₹3,000 and requires the third candle's volume to be greater than 20,000.
- Dashboard displays matches, candle directions, OHLCV details, CSV export, and optional manual Telegram alerts.

## Run

    pip install -r requirements.txt
    streamlit run app.py

## Data and limits

Yahoo Finance supplies the 15-minute intraday candles. Its intraday history is limited, so the date picker restricts rescans to the available recent window. Only completed candles are evaluated.

## Alerts and risk

Telegram alerts are sent when the user presses the dashboard alert button. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Secrets

Configure Telegram credentials through Streamlit Secrets. Never commit real API keys, bot tokens, PINs, TOTP seeds or other confidential values.
