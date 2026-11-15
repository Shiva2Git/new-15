# NSE Opening Momentum Scanner

Python + Streamlit dashboard for Nifty 500 EQ stocks, daily opening momentum, and intraday Fibonacci sweep/reclaim alerts.

## Opening scan

- Weekday automatic scan at 09:31 AM Asia/Kolkata.
- Stock universe loaded locally from repository nifty500.csv; only SERIES = EQ rows are included.
- Uses the first 15-minute candle (09:15–09:30 IST).
- Filters: gain >= 3.5% and candle close between ₹50 and ₹3,000.
- The existing opening scan currently uses Yahoo Finance 15-minute candles.
- Stores qualifying opening candles in SQLite by trading date and symbol.

## Fibonacci monitor

- Starts at 09:46 AM IST, after the 09:30–09:45 candle has time to complete.
- Checks only stocks already saved in today's opening watchlist.
- Scheduled at 09:46, then every 15 minutes (10:01, 10:16, ...) through 15:31 IST.
- Uses Angel One SmartAPI historical FIFTEEN_MINUTE candles for those shortlisted symbols.
- Applies a conservative 0.42-second gap between historical requests (about 2.38 requests/second, below the published 3 requests/second historical limit).
- Fibonacci is anchored to the opening qualifying candle: 0 at its high, 1 at its low.
- Support levels: 0.500, 0.618 and 0.786.
- Buy setup rule: a completed 15-minute candle's low must pierce below a level and its close must reclaim above that level.
- If a candle sweeps multiple levels, the deepest reclaimed level is used for the alert.
- Sends a Telegram photo with OHLC, the Fibonacci levels and the marked sweep candle.
- Saves alert status in SQLite and prevents duplicate sends for the same symbol/date/candle/level.
- Failed deliveries can be retried by later scheduled checks while the candle data remains available.

## Streamlit secrets

Add this to .streamlit/secrets.toml for local running, or the Streamlit app's Secrets settings when hosted. Do not commit real secrets.

    TELEGRAM_BOT_TOKEN = "YOUR_BASE64_ENCODED_TELEGRAM_BOT_TOKEN"
    TELEGRAM_CHAT_ID = "YOUR_TELEGRAM_CHAT_ID"

    [angelone]
    api_key = "YOUR_ANGELONE_API_KEY"
    client_code = "YOUR_CLIENT_CODE"
    pin = "YOUR_PIN"
    totp_secret = "YOUR_TOTP_SECRET"

For compatibility with the nested format, this is also supported:

    [telegram]
    bot_token_base64 = "YOUR_BASE64_ENCODED_TELEGRAM_BOT_TOKEN"
    chat_id = "YOUR_TELEGRAM_CHAT_ID"

The Telegram token reader follows the same flat root-level secret names used by the Kite repository. It accepts a Base64-encoded token in TELEGRAM_BOT_TOKEN, automatically decodes it, and also supports a plaintext token for older deployments. Do not add the Base64 value as an Angel One key or paste it into source code.

Angel One environment variables:
ANGELONE_API_KEY, ANGELONE_CLIENT_CODE, ANGELONE_PIN, ANGELONE_TOTP_SECRET.
Telegram environment variables:
TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, or TELEGRAM_BOT_TOKEN_BASE64.

## Run locally

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    streamlit run app.py

On Windows, activate with .venv\Scripts\activate.

## Date-based research

The date picker fetches the opening candle for a chosen date and stores the selected watchlist under that date. Yahoo Finance 15-minute history is limited to approximately the latest 60 days; older saved watchlists can still be read from SQLite.

## Deployment and reliability notes

APScheduler runs inside the Streamlit Python process. The scheduler only runs while that process is alive. Hosted Streamlit services can sleep, restart or scale down idle apps, so unattended scans and Telegram alerts are not guaranteed on an idle/sleeping instance. Use an always-on worker or external scheduler for dependable production monitoring.

The opening-universe scan is still Yahoo Finance based; the follow-up Fibonacci monitor uses Angel One historical candles. The selected-stock dashboard chart uses Angel One when configured and Yahoo Finance as a view-only fallback. The monitor makes one historical request per selected stock at a controlled rate, so total run time grows with watchlist size. API throttling, network delays, broker maintenance, incomplete candle publication or credential/session expiry can still cause a missed check. Review the dashboard's Telegram alert status and errors.

This app is an alert-only research tool. It does not place trades. A Fibonacci sweep/reclaim is a technical setup, not a guarantee of continuation or a recommendation to buy.

## Live buy-order pressure scanner

- Dedicated page: **Live Buy-Order Pressure**.
- Uses Angel One SmartAPI WebSocket V2 for NSE cash market (exchange type 1).
- Subscribes to DEPTH mode 4 for 20 aggregated bid/ask levels and LTP mode 1 for latest traded price. DEPTH packets do not carry LTP, so both streams are combined by symbol/token.
- Starts automatically from the in-process APScheduler at 09:30 AM IST on weekdays and evaluates snapshots every 5 seconds until 3:30 PM.
- Automatically reuses today's existing opening-momentum scan results from SQLite: first 09:15–09:30 15-minute candle gain >=3.5%, EQ series, price ₹150–₹3,000. No separate order-book watchlist is needed. The scanner saves results at 09:31; the 5-second job subscribes to those symbols as soon as they appear.
- Recalculates the ₹0.30 below-LTP window from the latest received LTP every five-second evaluation. Visible bid levels above LTP are tracked separately.
- Default Telegram alert conditions: at least 5,000 aggregate bid shares across at least two levels within ₹0.30 below LTP, OR at least 1,000 aggregate bid shares across one or more levels above LTP. Per-stock alert cooldown: 5 minutes.
- Stores five-second order-book snapshots and alert history in SQLite; old snapshots are pruned daily.
- Angel One DEPTH mode permits at most 50 NSE cash tokens per WebSocket subscription. The scanner refuses to silently truncate larger selections.
- SmartAPI WebSocket prices are supplied in paise and converted to rupees before comparisons.
- Market depth is aggregated displayed liquidity. It does not reveal each investor's complete order queue or confirm execution; orders can be modified or cancelled. Alerts are research signals, not trade instructions.
- WebSocket and APScheduler run inside the Streamlit process. Keep the app process awake for unattended operation; Streamlit Cloud sleep/restarts can interrupt monitoring. For dependable production use, run a persistent worker.

The scanner is alert-only and never places orders.