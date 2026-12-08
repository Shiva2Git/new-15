# NEW-15 · Timeframe-Driven Bullish Pattern Scanner

A Streamlit research scanner for NSE EQ stocks. The selected timeframe is controlled from Global Settings and is shared by manual scans, the automatic scheduler, charts and Telegram alerts.

## Active scanner

- Reads the stock universe from nifty.csv and includes rows whose SERIES is EQ.
- Global Settings supports 5-minute, 15-minute, 1-hour and daily candles. The scanner uses only the one selected timeframe.
- Evaluates completed candles only; an in-progress candle is never used.
- Checks the latest three completed candles for the selected trading date.
- Candle 1 must be bullish (close greater than open).
- Candle 2 and Candle 3 may each be bullish or bearish; their colours do not need to be different.
- Each of Candles 2 and 3 must have a real body smaller than Candle 1's real body.
- Applies a price filter of ₹150–₹3,000 and requires the third candle's volume to be greater than 20,000.
- The dashboard displays matches, candle directions, OHLCV details, CSV export and recent automatic scheduler activity.

## Automatic scheduler

- APScheduler is started by the main dashboard and checks the saved Global Settings timeframe every 15 seconds. This 15-second check is only a clock/settings check; it does not download all timeframe datasets.
- At any moment, only the single timeframe saved in Global Settings is active. The NIFTY availability check and stock-universe download both use that selected timeframe's interval; the other three intervals are not requested by the pattern scheduler.
- A scan is triggered 45 seconds after the selected timeframe's candle closes, allowing the data feed time to publish the completed candle.
- 5m: checks each 5-minute close from 09:20 through 15:30 IST.
- 15m: checks each 15-minute close from 09:30 through 15:30 IST.
- 1h: checks hourly closes from 10:15, then each hour, with the final session close at 15:30 IST.
- 1d: checks after the 15:30 IST session close.
- New matches are sent automatically to the configured Telegram chat. Scan runs and alert keys are stored in SQLite to avoid duplicate scans and duplicate alerts.
- The scheduler can be switched on or off in Global Settings. It is enabled by default.
- The existing 15:35 weekday storage-maintenance job remains enabled.

The scheduler runs inside the Streamlit application process. It can scan while that process is awake, but a sleeping, stopped or restarted hosting process cannot execute jobs while it is unavailable. The app must be awake during market hours for automatic scans. This in-app scheduler is not a guaranteed 24/7 external worker.

## Run

    pip install -r requirements.txt
    streamlit run app.py

## Data and limits

Yahoo Finance supplies the intraday candles. The date picker limits manual rescans to the available history window for the selected interval. Only completed candles are evaluated.

## Alerts and risk

Automatic and manual Telegram alerts are research notifications only. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Secrets

Configure Telegram credentials through Streamlit Secrets. Never commit real API keys, bot tokens, PINs, TOTP seeds or other confidential values.
