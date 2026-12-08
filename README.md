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
- Existing pattern notifications use the SQLite run/alert ledger. Breakout BUY alerts use the SQLite `pattern_breakout_daily_alerts` table keyed by trading date + stock symbol, shared across all timeframes in the same app filesystem.
- The automatic scheduler uses a Linux `fcntl` lock file under the SQLite data directory. Only one process sharing that filesystem can own and run the scheduler; competing processes do not start another scheduler.
- When a breakout BUY is reserved, SQLite marks it `sending` before contacting Telegram. A verified response marks it `sent`; interrupted or ambiguous delivery is marked `uncertain`. Both statuses block further BUY alerts for that stock for the rest of the trading day.
- Telegram sends only when an actual completed-candle pattern/breakout match passes all configured price and volume conditions. No match means no pattern alert.
- The scheduler can be switched on or off in Global Settings. It is enabled by default.
- The existing 15:35 weekday storage-maintenance job remains enabled.

The scheduler still runs inside the Streamlit application process. The SQLite lock prevents duplicate schedulers only when app processes share the same local filesystem. Streamlit Community Cloud does not guarantee that files written inside the app container survive a full container replacement/rebuild. The startup candle-history guard prevents the automatic scheduler from replaying older same-day signals after a normal process restart, but the daily SQLite ledger itself may be lost if the local database file is reset. Keep backups if long-term alert history is important. The app must also be awake during market hours; an in-app scheduler cannot scan while Community Cloud hibernates or stops the app. Continuous scanning while the dashboard sleeps requires a separate always-on worker.

## Run

    pip install -r requirements.txt
    streamlit run app.py

## Data and limits

Yahoo Finance supplies the intraday candles. The date picker limits manual rescans to the available history window for the selected interval. Only completed candles are evaluated.

## Alerts and risk

Automatic and manual Telegram alerts are research notifications only. The app does not place broker orders and does not guarantee that a chart pattern will lead to a price increase. Verify liquidity, current price and risk independently.

## Secrets

Configure Telegram and any other credentials through Streamlit Secrets. The scanner uses SQLite at `data/market_watch.db` and requires no `DATABASE_URL`. Never commit API keys, bot tokens, PINs, TOTP seeds or other confidential values.
