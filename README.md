# NSE Opening Momentum Scanner

Python + Streamlit dashboard scanning the Nifty 500 for stocks whose first completed 15-minute NSE candle (09:15–09:30 IST) gains at least 3.5%, with candle close between ₹50 and ₹3,000.

## Features

- Weekday automatic scan scheduled for 09:31 AM Asia/Kolkata.
- Date picker to fetch a chosen trading date or browse that date's saved watchlist and stock details.
- Manual date-specific fetch button using the same rules as the scheduled scan.
- Stock universe loaded locally from the repository's nifty500.csv file; only rows with SERIES = EQ are scanned.
- 15-minute candles fetched through Yahoo Finance.
- SQLite watchlist stored by trading date and symbol.
- Duplicate protection preserves the first qualifying snapshot per symbol per day.
- Dashboard table with full OHLCV details, selected-stock metrics, scan activity, historical watchlists and CSV export.
- Date-specific results are stored under the selected trading date; an existing symbol/date snapshot is preserved against duplicate inserts.

## Run locally

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    streamlit run app.py

Windows activation: .venv\Scripts\activate

## Rules

- Universe: Nifty 500 constituents filtered to NSE EQ series only.
- Candle: first 15-minute candle, 09:15–09:30 IST.
- Gain: ((close - open) / open) * 100 >= 3.5.
- Price: candle close between ₹50 and ₹3,000 inclusive.
- SQLite database: data/market_watch.db.

## Deployment note

APScheduler runs inside the Streamlit process. It only runs while that process is alive. Hosted Streamlit services can sleep, restart or scale down idle apps, so an in-process scheduler is not a guaranteed unattended scheduler. For reliable automated scans use an always-on worker or external scheduler. Manual fetch remains available whenever the app is running.

The nifty500.csv file must be present beside app.py. Yahoo Finance generally limits 15-minute intraday history to approximately the latest 60 days. Older dates can still be viewed if their watchlist was previously saved in SQLite, but cannot be fetched anew through this data source. Intraday coverage, rate limits and delays are outside this application's control. Verify candle timestamps and data quality before relying on results. Exchange holidays are not integrated yet; weekday holidays can produce an empty scan.

Research/watchlist tool only. No automated trading.
