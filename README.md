# NEW-15 · 15-Minute Bullish Pattern Scanner

A Streamlit research scanner for NSE EQ stocks. The detector looks for a bullish gain/impulse candle followed by two controlled candles that both hold above the first candle's 0.5 Fibonacci retracement.

## Active scanner

- Reads the stock universe from `nifty.csv` and includes rows whose `SERIES` is `EQ`.
- Uses completed 15-minute candles only; an in-progress candle is never evaluated.
- Checks each rolling sequence of three completed 15-minute candles during the selected trading date and keeps the latest valid match per stock.
- Candle 1 must be bullish, with body at least 60% of its total range and each wick at most 20% of its range.
- Candle 2 and Candle 3 may each be bullish or bearish; their colours do not need to be different.
- The 0.5 Fibonacci level is calculated from Candle 1 as `(high + low) / 2`.
- If either Candle 2 or Candle 3 trades below that level (including a wick breach, even if the candle closes above it), the setup is rejected. Touching the level without going below it is allowed.
- Each of Candles 2 and 3 must have body at most 40% of its range and each wick at most 30% of its range.
- Applies a price filter of ₹150–₹3,000 and requires the third candle's volume to be greater than 20,000.
- Dashboard displays matches, candle directions, OHLCV details, the Candle 1 0.5 Fib line, CSV export, and optional manual Telegram alerts.

## Run

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Data and limits

Yahoo Finance supplies the 15-minute intraday candles. Its intraday history is limited, so the date picker restricts rescans to the available recent window. Only completed candles are evaluated.

## Alerts and risk

Telegram alerts are sent when the user presses the dashboard alert button. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Secrets

Configure Telegram credentials through Streamlit Secrets. Never commit real API keys, bot tokens, PINs, TOTP seeds or other confidential values.
