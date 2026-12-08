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
- The dashboard displays one combined current-matches table for existing pattern matches and breakout BUY setups, plus the selected stock's candlestick chart and CSV export.

## Automatic scheduler

- APScheduler is started by the main dashboard and checks the saved Global Settings timeframe every 15 seconds. This 15-second check is only a clock/settings check; it does not download all timeframe datasets.
- At any moment, only the single timeframe saved in Global Settings is active. The NIFTY availability check and stock-universe download both use that selected timeframe's interval; the other three intervals are not requested by the pattern scheduler.
- A scan is triggered 45 seconds after the selected timeframe's candle closes, allowing the data feed time to publish the completed candle.
- 5m: checks each 5-minute close from 09:20 through 15:30 IST.
- 15m: checks each 15-minute close from 09:30 through 15:30 IST.
- 1h: checks hourly closes from 10:15, then each hour, with the final session close at 15:30 IST.
- 1d: checks after the 15:30 IST session close.
- Existing pattern notifications use the app's local run ledger. Breakout BUY alerts use a separate persistent PostgreSQL ledger keyed by trading date + stock symbol, shared across timeframes and app processes.
- The automatic scheduler uses a PostgreSQL session advisory lock. Only the Streamlit process holding that lock may execute scheduled market scans; other app processes do not start another scheduler.
- When a breakout BUY is reserved, it is marked `sending` before contacting Telegram. A verified response marks it `sent`; an interrupted/ambiguous delivery is marked `uncertain` and remains blocked for the rest of that trading day to avoid duplicate messages.
- If the PostgreSQL connection is not configured or unavailable, the automatic scheduler and breakout BUY sending fail closed. The scanner will not silently fall back to ephemeral SQLite for the daily BUY lock.
- The scheduler can be switched on or off in Global Settings. It is enabled by default.
- The existing 15:35 weekday storage-maintenance job remains enabled.

The scheduler still runs inside the Streamlit application process. PostgreSQL prevents multiple app processes from running it at once and preserves BUY-alert locks across restarts, but PostgreSQL does not keep the scheduler alive when Community Cloud hibernates or stops the app. The app must be awake during market hours. This is not a guaranteed 24/7 worker; continuous scanning during app sleep requires a separate always-on worker service.

## Run

    pip install -r requirements.txt
    streamlit run app.py

## Data and limits

Yahoo Finance supplies the intraday candles. The date picker limits manual rescans to the available history window for the selected interval. Only completed candles are evaluated.

## Alerts and risk

Automatic and manual Telegram alerts are research notifications only. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Streamlit Community Cloud persistent database

Community Cloud does not guarantee persistence for files written into the app container. To preserve one-BUY-alert-per-stock-per-day protection across restarts, configure an external PostgreSQL database.

1. Create a PostgreSQL database with a provider you trust (for example, a managed PostgreSQL service).
2. Copy its connection URL. Use the provider's TLS/SSL connection string. Because scheduler ownership uses a PostgreSQL session advisory lock, use a direct or session-pooled connection URL; do not use a transaction-pooling URL that changes the database session between statements.
3. In Streamlit Community Cloud, open the app settings, then **Secrets**, and add:

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DATABASE?sslmode=require"
```

4. Save the secrets and reboot the app. Do not commit the real URL to GitHub.
5. Check the dashboard sidebar. It should show **Automatic scheduler ON** and say scheduler ownership is protected by a PostgreSQL advisory lock.

The app creates these tables automatically:
- `new15_daily_buy_alerts`: one persistent breakout BUY claim per trading date + symbol.
- `new15_scheduler_heartbeat`: identifies the active scheduler lock holder.

The remaining application tables continue to use the existing local SQLite database. For guaranteed 24/7 scanning, run the scheduler as a separate always-on worker; Community Cloud may hibernate the dashboard after inactivity.

## Secrets

Configure PostgreSQL, Telegram and any other credentials through Streamlit Secrets. Never commit real database URLs, API keys, bot tokens, PINs, TOTP seeds or other confidential values.
