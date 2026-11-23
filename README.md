# NSE Opening Momentum Scanner

Python + Streamlit dashboard for Nifty 500 EQ stocks, daily opening momentum, intraday Fibonacci sweep/reclaim alerts, live order-book pressure and three-agent stock intelligence.

## Existing opening scan

- Weekday automatic scan at 09:31 AM Asia/Kolkata.
- Stock universe loaded locally from nifty500.csv; only SERIES = EQ rows are included.
- Uses the first 15-minute candle (09:15–09:30 IST).
- Default filters in `scanner.py`: gain 6%–9% (configurable in the dashboard) and candle close between ₹150 and ₹3,000.
- Uses Yahoo Finance 15-minute candles and stores qualifying opening candles in SQLite by trading date and symbol.

## Global reversal AI provider

The sidebar has one global **Active provider for Live + Historical Replay** selector. It is persisted in SQLite and controls both the live 15-minute reversal monitor and Historical Market Replay. Switching providers changes the next AI request in both workflows; it does not change the opening-stock selection, the four existing strategies, candle data sources, or Telegram safety validation. OXIONAI remains available as a separate provider choice. The default provider is OxionAI. Provider failures are surfaced rather than silently switching to the other provider.

For NaraRouter, add these root-level Streamlit Secrets:

```toml
NARAROUTER_API_KEY = "sk-nry-your-key"
NARAROUTER_MODEL = "deepseek-3.2"
```

`NARAROUTER_MODEL` is optional; when omitted, the app selects the first model returned by the authenticated `/v1/models` endpoint. If configured, the model must be present in that account's available model list. Use the dashboard's **Test [provider] connection** button after changing the provider. OxionAI continues to use `OXIONAI_API_KEY` and optional `OXIONAI_MODEL`. Never commit provider API keys to Git.

NaraRouter uses the documented OpenAI-compatible `https://router.bynara.id/v1/chat/completions` endpoint, Bearer authentication, and `reasoning_effort="medium"`. Both providers return the same structured reversal schema so the existing local confidence, freshness, entry/stop/target and point-in-time replay checks remain in force. No automatic trading is performed.

## Three-agent intelligence

The new **Three-Agent Intelligence** page consumes only symbols already saved by the opening scanner. It does not change scanner filters or add stocks.

1. **Agent 1 — News intelligence:** reads recent Google News RSS headlines, caches them for 15 minutes and labels keyword sentiment positive, neutral, negative or unknown. Headlines include source links and publication timestamps. This is a lightweight classifier, not verified fundamental research.
2. **Agent 2 — Volume and order flow:** reads Angel One five-minute volume, compares the latest bar with the prior 20 completed bars, calculates 5/10/20-session daily returns, and displays existing Angel One DEPTH WebSocket near-LTP bid/ask pressure when available. Daily history is cached for 30 minutes. Displayed depth is not proof of executed or institutional buying.
3. **Agent 3 — Entry intelligence:** uses completed five-minute candles. An early setup requires a sweep below the prior 12-bar liquidity low with reclaim, bullish displacement body at least 1.2 times the median of the prior eight candle bodies, and a bullish three-candle FVG. A confirmed entry requires a later FVG retest and bullish close above the FVG midpoint. A close below setup invalidation marks it invalidated. Telegram/dashboard include FVG, reference price, invalidation and a 2R reference target.

The coordinator runs every 60 seconds during NSE market hours. It uses completed five-minute candles, rejects stale intraday bars, persists setup state in SQLite, and can retry failed or abandoned Telegram alert claims. Telegram sends early setup and confirmed entry alerts separately. The research score is heuristic, not backtested or calibrated; it is not a probability or guaranteed win rate. Fibonacci alerts older than 20 minutes and three-agent setups with five-minute data older than 10 minutes are suppressed to reduce delayed live alerts.

## Strategy 1 — 15-minute opening-range breakout

- Uses the same day's saved opening-momentum watchlist.
- Candle 1 (09:15–09:30 IST) must close above its open.
- Candle 2 (09:30–09:45 IST) must close within candle 1's high–low range and have a positive lower wick.
- Candle 2 high and low define the breakout range and invalidation reference.
- A completed 5-minute candle in the third 15-minute window (09:45–10:00 IST) must trade strictly above candle 2 high.
- The monitor checks every 60 seconds until 10:05 AM and sends at most one Telegram alert per symbol per day. It uses Angel One 5-minute data and ignores unfinished bars.
- The alert's entry is a reference at candle 2 high; stop/invalidation is candle 2 low. The illustrative 2R target is informational, not a recommendation.

## Strategy 3 — price-action bullish reversal

- Replaces the former three-candle first-high breakout rule; no Fibonacci sweep is required.
- The 09:15–09:30 IST 15-minute candle must still gain inclusively 3%–9%.
- Requires a three-candle bearish structure (successive lower highs and lower lows), then a bullish lower-wick rejection at the local support area.
- Requires a bullish market-structure shift: a completed candle closes above the preceding three-candle local swing high.
- Then requires a later completed bullish retest candle to trade back into the broken level's tolerance band and close back above that level. A failed retest or break below the rejection low invalidates the setup.
- Entry reference is the retest candle close; invalidation is the rejection low; the backtest uses a 2R target and assumes stop first if stop and target are touched in the same candle.
- Angel One completed 15-minute candles power live monitoring; Yahoo Finance 15-minute candles power historical testing. One alert per symbol per day. The price-action stages are mandatory; displacement and relative volume contribute only to an informational quality score.
- This is a research rule, not a proven profitable setup. Validate across multiple market periods with costs and slippage before relying on alerts.

## Unified historical backtest

- One page: **Unified Historical Backtest** (`pages/3_Unified_Backtest.py`) replaces the separate Opening Range and Fibonacci backtest pages.
- Select one trading date and click **Download all stocks & run both backtests**.
- The page downloads 15-minute candles for the full EQ universe from Yahoo Finance (`.NS` tickers) in batches of 20, persisting progress in SQLite so the job can resume after a rerun. This page does not call Angel One.
- Once all symbols have been processed, all three strategies run automatically for the selected session and matching symbols are reported to Telegram.
- Yahoo Finance failures and missing symbols are shown separately. The date picker is restricted to the latest approximately 60 days supported by Yahoo Finance intraday history. The backtest reads only SQLite rows tagged `Yahoo Finance`, never Angel One archive rows.
- Results can be downloaded as CSV. This is historical-data retrieval and research only; it does not place orders.

## Existing features retained

- Fibonacci reversal monitor on the opening candle's 0.500, 0.618 and 0.786 levels. BUY requires the exact A/B/C/D sequence: A no Fib sweep; B sweeps and reclaims a Fib level; C closes above A high; D closes bullish above C close. Entry reference is D close and invalidation reference is B low. Uses completed 15-minute Angel One candles.
- Order-book monitoring implementation is present in `orderbook_monitor.py`; the current `pages/` tree does not expose a dedicated order-book dashboard page.
- Existing Telegram credential decoding and alert-only workflow.
- Date-based watchlist history and SQLite storage.

## Streamlit secrets

Add credentials in Streamlit Secrets; never commit real credentials.

    TELEGRAM_BOT_TOKEN = "YOUR_BASE64_ENCODED_TELEGRAM_BOT_TOKEN"
    TELEGRAM_CHAT_ID = "YOUR_TELEGRAM_CHAT_ID"

    [angelone]
    api_key = "YOUR_ANGELONE_API_KEY"
    client_code = "YOUR_CLIENT_CODE"
    pin = "YOUR_PIN"
    totp_secret = "YOUR_TOTP_SECRET"

## Run locally

    pip install -r requirements.txt
    streamlit run app.py

## Reliability and limitations

APScheduler and the agent loop run inside the Streamlit Python process. The order-book monitor module is not started by the main app in the current branch. Hosted app sleep/restarts can interrupt monitoring. For dependable unattended monitoring use a persistent worker. Angel One API throttling/session expiry, data delays, network failure and provider availability can cause missed updates. Google News RSS coverage can be incomplete. News sentiment is a keyword heuristic; technical rules and confidence score require historical validation before live reliance.

**Alert-only:** this app does not connect to a trading execution endpoint and never places orders. Every signal requires manual review and risk control.


## Local ML/DL model and cloud persistence

The Model Lab page (`pages/7_Model_Lab.py`) hosts a small two-hidden-layer neural network in the Streamlit Community Cloud app process. It learns only from resolved, manually verified strategy outcomes; the existing Strategy 1/2/3 detectors and the mandatory 09:15–09:30 3%–9% eligibility rule remain deterministic and unchanged. Model predictions are advisory and must not create, suppress, or execute orders.

### Streamlit Community Cloud setup

Community Cloud's local filesystem is ephemeral and an app can sleep, so do not store the authoritative model only under the app directory. Create a **private GitHub Gist** and configure these Streamlit Secrets:

```toml
MODEL_GIST_ID = "private-gist-id"
MODEL_GIST_TOKEN = "github-token-with-gist-scope"
OXIONAI_API_KEY = "your-oxionai-api-key"
OXIONAI_MODEL = "optional-exact-model-id-from-https://www.oxionai.com/v1/models"
```

The model state (weights, validated outcome examples, model version and metrics) is saved as `new15_local_model_backup.json` in that private Gist. Never commit tokens, API keys, trained model backups, or private feedback into this repository. Download and restore are available from Model Lab. Import validates the backup schema before replacing the persisted state.

### Daily Telegram backup

Add these GitHub Actions repository secrets: `MODEL_GIST_ID`, `MODEL_GIST_TOKEN`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_CHAT_ID`. The `Daily Local Model Backup` workflow runs weekdays at 18:00 IST (12:30 UTC) and can also be started manually. It retrieves the latest private-Gist model backup and sends it as a Telegram document. GitHub Actions does not read Streamlit's ephemeral disk; the private Gist is the durable hand-off.

### OxionAI review

The API client uses `https://www.oxionai.com/v1`, discovers available chat models through `/models`, and validates the configured model ID before inference. The dashboard's OxionAI connection test checks model discovery. OxionAI's independent reversal monitor reads only the existing daily selected-stock watchlist (09:15–09:30 gain 3%–9%), fetches completed 15-minute Angel One candles, and asks the model to identify potential bullish reversal points. It checks at most 24 recent completed candles per selected stock and sends stocks in batches of six. It analyzes each symbol again only after a new 15-minute candle closes. A BUY candidate must pass local validation for selected symbol, exact candle timestamps, freshness, confidence (at least 75), valid entry/stop/targets, and distance from the latest close before Telegram delivery. Rejected candidates remain non-alerts. The OxionAI message is research-only; no orders are placed. The original four strategy detectors remain independent and unchanged. The older OxionAI review of local neural-network predictions is still advisory and is stored separately from verified training outcomes. The Historical Market Replay page also has an `Enable OXIONAI reversal analysis` option (enabled by default). At each replay candle it sends only the already-eligible 3%-9% stocks and candles visible up to that simulated point, in batches of six. The replay-specific prompt requires a BUY reversal to confirm on the current replay candle; local validation rejects earlier/future timestamps, evidence candles not yet visible, low confidence, invalid risk ordering, and entries too far from the replay close. Results and rejection reasons appear in the replay page, and accepted alerts use the existing TEST · HISTORICAL MARKET REPLAY Telegram format. This invokes live OxionAI API calls while replaying, so request usage depends on the number of eligible stocks and replay candles. No future market candles are sent to the model and no orders are placed.

### Learning safeguards and current scope

- The network is a lightweight NumPy feed-forward neural network with two hidden layers, suitable for CPU-only app hosting; it is not a pretrained foundation model.
- At least 50 resolved examples and both outcome classes are required before training.
- Training metrics shown are in-sample diagnostics only; they are not evidence of out-of-sample profitability. Do chronological walk-forward validation before relying on a model version.
- OxionAI feedback is retained separately and never silently promoted to a verified label.
- The current Model Lab allows manual recording of verified outcomes and manual training. Automatic ingestion of every live signal and automatic outcome resolution are not wired into the existing strategy alert pipeline yet.
- No strategy rule, 09:15–09:30 filter, backtest result, or order-execution behavior is modified by this feature.
