# NSE Opening Momentum Scanner

Python + Streamlit dashboard for Nifty 500 EQ stocks, daily opening momentum, intraday Fibonacci sweep/reclaim alerts, live order-book pressure and three-agent stock intelligence.

## Existing opening scan

- Weekday automatic scan at 09:31 AM Asia/Kolkata.
- Stock universe loaded locally from nifty500.csv; only SERIES = EQ rows are included.
- Uses the first 15-minute candle (09:15–09:30 IST).
- Default filters in `scanner.py`: gain 6%–9% (configurable in the dashboard) and candle close between ₹150 and ₹3,000.
- Uses Yahoo Finance 15-minute candles and stores qualifying opening candles in SQLite by trading date and symbol.

## Global independent bullish pullback AI

The sidebar has one global **Active provider for Live + Historical Replay** selector. Gemini is the default provider; OxionAI and NVIDIA Nemotron 3.5 Lightning Free are also independently selectable. The same provider router is used by live reversal detection and Historical Market Replay. Gemini failures can optionally fall back to OxionAI; this is enabled by default and can be disabled in the sidebar. Fallback calls use the OxionAI API and may incur its own usage or charges. Nemotron streams through the Vercel AI SDK for Python and Vercel AI Gateway; it does not silently fall back to another provider.

Add these root-level Streamlit Secrets:

```toml
GEMINI_API_KEY = "your-google-ai-studio-api-key"
GEMINI_MODEL = "gemini-2.5-flash"
AI_GATEWAY_API_KEY = "your-vercel-ai-gateway-api-key"
NEMOTRON_MODEL = "nvidia/nemotron-3.5-lightning-free"
OXIONAI_API_KEY = "your-oxionai-api-key"
OXIONAI_MODEL = "optional-exact-model-id"
```

The dashboard **Test connection** button checks the selected provider: Gemini model discovery, OxionAI model discovery, or a real short Nemotron streaming request. The default model is `gemini-2.5-flash`; it must appear in the models available to the API key. Get a key from Google AI Studio. Free-tier limits and model availability vary by account, region and time; check Google AI Studio before relying on free quota. Never commit API keys. For Nemotron, create an AI Gateway key in Vercel and add `AI_GATEWAY_API_KEY` to Streamlit Secrets. `NEMOTRON_MODEL` is optional; the default is `nvidia/nemotron-3.5-lightning-free`. The Python AI SDK requires Python 3.12+, pinned by `runtime.txt`, and is installed from `requirements.txt`. Important: Vercel's free Nemotron trial may log prompts and outputs for NVIDIA model improvement. Only public market candles and non-sensitive analysis data should be sent; do not include personal or confidential information.

All three providers use the same independent price-action brief: find a bullish buy-the-pullback setup from raw OHLCV only. The model assesses bullish structure, a controlled retracement to visible support/breakout structure, whether the area holds, weakening selling pressure, and a current completed-candle bullish trigger. It returns the observed structure, pullback zone, trigger evidence, entry, invalidation stop, and targets. The four existing strategy engines, their signals, scores, rules, and outcomes are not inputs to this AI analysis and are not used to train it. The fixed 09:15–09:30 3%–9% stock filter remains only an eligibility gate. Existing local confidence, freshness, entry/stop/target and point-in-time replay validation remain in force. Replay sends only candles visible at the simulated time. No automatic trading is performed.

### AI multi-timeframe analysis

The independent AI reversal workflow now receives three separate completed OHLCV datasets:

- **1H:** primary market direction, major swing structure and key supply/demand levels.
- **15M:** reversal structure, liquidity sweep, market-structure shift and controlled pullback zone.
- **5M:** latest completed entry trigger, rejection/displacement evidence and invalidation.

Live monitoring requests 1H and 15M candles from Angel One SmartAPI and 5M candles from its dedicated five-minute endpoint. Historical Market Replay archives Yahoo Finance 60-minute, 15-minute and 5-minute candles separately in SQLite; the 1H archive includes a 14-calendar-day lookback for trend context. It does not construct 1H candles from 15M candles or 5M candles from 15M candles. A symbol is passed to AI only when all three timeframe feeds have completed candles available at the live/replay clock. Replay filters each timeframe independently so no candle that finishes after the simulated clock is supplied. The AI's reversal timestamp and evidence timestamps must refer to the latest completed 5M trigger candles.

The professional top-down sequence is **1H trend → 15M reversal/pullback → 5M trigger**. Missing or conflicting timeframe context should produce WATCH/NO_TRADE rather than a forced BUY. The existing 09:15–09:30 3%–9% eligibility filter and all four local strategy engines remain unchanged; their signals and scores are not AI inputs. AI analysis remains alert-only and never places broker orders.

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

### Independent AI bullish pullback analysis

The global AI monitor reads only the existing daily selected-stock watchlist (09:15–09:30 gain 3%–9%) and raw completed multi-timeframe OHLCV candles. NVIDIA Nemotron (`nvidia/nemotron-3.5-lightning-30b-a3b`) is the default external provider; OxionAI is an optional alternative. It asks the selected provider to independently find bullish buy-the-pullback setups, not to execute or reproduce any of the four existing strategy engines. The four strategy names, signals, scores, conditions and outcomes are not included in the model prompt and are not used as AI training labels.

The model looks for bullish market structure, a controlled pullback to a visible breakout/swing/support area, evidence that the area is holding, weakening selling pressure, and a bullish trigger on the latest completed candle. It returns the structure, pullback zone, trigger evidence, evidence timestamps, entry, stop below invalidation, and targets. Missing trend, pullback, support hold or current trigger means WATCH or NO_TRADE. Live monitoring uses up to 24 recent completed candles per stock and sends stocks in batches of six. A BUY must pass local validation for selected symbol, exact candle timestamps, freshness, confidence (at least 75), valid entry/stop/targets, and distance from the latest close before Telegram delivery.

Historical Market Replay uses the same global provider and independent pullback brief, with only candles visible at the simulated time. Replay validation rejects future/delayed timestamps, evidence candles not yet visible, low confidence, invalid risk ordering, and entries too far from the replay close. The model does not receive outputs from Strategies 1–4. NVIDIA failures can use OxionAI only when the optional backup setting is enabled. All AI messages are research-only; no orders are placed.

### Learning safeguards and current scope

- The network is a lightweight NumPy feed-forward neural network with two hidden layers, suitable for CPU-only app hosting; it is not a pretrained foundation model.
- At least 50 resolved examples and both outcome classes are required before training.
- Training metrics shown are in-sample diagnostics only; they are not evidence of out-of-sample profitability. Do chronological walk-forward validation before relying on a model version.
- OxionAI feedback is retained separately and never silently promoted to a verified label.
- The current Model Lab allows manual recording of verified outcomes and manual training. Automatic ingestion of every live signal and automatic outcome resolution are not wired into the existing strategy alert pipeline yet.
- No strategy rule, 09:15–09:30 filter, backtest result, or order-execution behavior is modified by this feature.


### Global local-model inference switch

The sidebar toggle **Enable local ML model for signal analysis** controls only local neural-network inference attached to strategy alerts. When ON, the trained local model can add its advisory prediction alongside the external AI workflow. When OFF, signal enrichment skips local-model loading/prediction and its OxionAI local-prediction critique; the external provider remains active. The setting is persisted in SQLite. Model Lab training, historical outcome import, manual verified-outcome recording, backup download and restore remain available even while inference is OFF. NVIDIA Nemotron is the default external reversal-analysis provider; selecting another provider remains optional.
