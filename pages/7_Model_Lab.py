import streamlit as st

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from ml_historical_training import (
    backtest_symbol,
    download_symbol_history,
    get_token_map,
    load_eq_universe,
    six_month_start,
    trades_to_csv,
)
from ml_learning import add_outcome, backup_bytes, import_backtest_csv, load_state, restore_bytes, save_state, train

IST = ZoneInfo("Asia/Kolkata")
TRAIN_BATCH_SIZE = 5


def persist_model_state(current_state):
    try:
        saved = save_state(current_state)
        st.session_state["model_lab_unsaved_state"] = saved
        st.session_state["model_lab_storage_error"] = None
        return saved
    except Exception as exc:
        st.session_state["model_lab_unsaved_state"] = current_state
        st.session_state["model_lab_storage_error"] = str(exc)
        raise


st.set_page_config(page_title="Local ML/DL Model Lab", page_icon="🧠", layout="wide")
st.title("🧠 Local ML / Deep Learning Model Lab")
st.caption("A lightweight neural network runs inside the Streamlit app process. Model state is persisted to a private GitHub Gist because Community Cloud local files are ephemeral.")

try:
    state = st.session_state.get("model_lab_unsaved_state") or load_state()
    storage_error = None
except Exception as exc:
    state = None
    storage_error = str(exc)

if storage_error:
    st.error(f"Could not load persistent model state: {storage_error}")
    st.warning("Your GitHub Gist file exists but its contents cannot currently be parsed. This is a backup-file problem, not Streamlit's ephemeral filesystem.")
    st.subheader("Recover model storage")
    recovery_file = st.file_uploader("Restore a previously downloaded valid model backup", type=["json"], key="recovery_backup")
    if recovery_file and st.button("Validate and restore backup to GitHub Gist"):
        try:
            restored = restore_bytes(recovery_file.getvalue())
            persist_model_state(restored)
            st.success("Backup validated and restored. Reloading Model Lab.")
            st.rerun()
        except Exception as exc:
            st.error(f"Backup restore failed: {exc}")
    st.divider()
    st.caption("Only use this if you do not have a valid backup: it replaces the unreadable Gist model file with a fresh empty state. Previous training examples and weights in that file will no longer be available from the current Gist revision.")
    if st.button("Replace unreadable Gist file with a fresh empty model", type="secondary"):
        try:
            persist_model_state({"schema_version": 1, "feature_version": 1, "model_version": 0,
                        "trained": False, "weights": None, "examples": [], "predictions": [],
                        "feedback": [], "metrics": {}, "updated_at": None})
            st.success("Persistent model storage initialized. Reloading Model Lab.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not initialize model storage: {exc}")
elif state is not None:
    eligible_examples = sum(1 for item in state.get("examples", []) if item.get("source") in ("historical_backtest", "manual_verified"))
    a, b, c = st.columns(3)
    a.metric("Model version", state.get("model_version", 0))
    b.metric("Verified training examples", eligible_examples, help="Unclassified legacy/test records are preserved but excluded from training.")
    c.metric("Trained", "Yes" if state.get("trained") else "Not yet")
    if state.get("metrics"):
        st.json(state["metrics"])
    st.info("The network learns from completed outcome labels. OxionAI feedback is stored separately and is never treated as a verified result.")

    st.subheader("Record a resolved alert outcome")
    with st.form("outcome_form"):
        strategy = st.selectbox("Strategy", ["strategy_1", "strategy_2", "strategy_3"])
        symbol = st.text_input("Symbol")
        outcome_r = st.number_input("Realized result in R (positive = profitable)", value=1.0, step=0.25)
        features_json = st.text_area("Signal evidence JSON", value='{"eligibility_candle_gain_pct": 4.5}', height=110)
        submitted = st.form_submit_button("Save verified outcome")
    if submitted:
        try:
            import json
            payload = json.loads(features_json)
            state = add_outcome(state, strategy, payload, outcome_r, symbol=symbol)
            state = persist_model_state(state)
            st.success("Verified outcome saved to private persistent model storage.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not save outcome: {exc}")

    st.subheader("Import verified historical backtest outcomes")
    st.caption("Upload trades_YYYY-MM-DD.csv from the updated Yahoo Finance historical backtest. Only completed trades with signal-time candle context are imported; duplicate trades are skipped.")
    backtest_csv = st.file_uploader("Historical backtest trades CSV", type=["csv"], key="model_backtest_csv")
    if backtest_csv and st.button("Import backtest outcomes"):
        try:
            state, imported_count = import_backtest_csv(state, backtest_csv.getvalue())
            state = persist_model_state(state)
            st.success(f"Imported {imported_count} new historical outcomes. Existing examples were preserved.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not import backtest outcomes: {exc}")

    st.subheader("Six-month historical download & automatic training")
    st.caption(
        "Uses Angel One SmartAPI 15-minute historical candles for the full EQ universe, "
        "runs your existing three strategies with the unchanged 09:15–09:30 3%–9% eligibility rule, "
        "imports completed outcomes, then trains automatically. This is market-data access only; "
        "no order placement or trading account execution is used."
    )
    try:
        training_symbols, training_companies = load_eq_universe()
        training_end = datetime.now(IST).date() - timedelta(days=1)
        training_start = six_month_start(training_end)
        st.caption(
            f"Historical window: {training_start.isoformat()} to {training_end.isoformat()} · "
            f"{len(training_symbols):,} EQ symbols · Angel One SmartAPI"
        )
    except Exception as exc:
        training_symbols, training_companies = [], {}
        st.error(f"Could not prepare the EQ universe: {exc}")

    job = state.get("six_month_training_job") or {}
    job_status = job.get("status", "idle")
    if job_status in ("downloading", "training"):
        st.info(
            f"Six-month job: {job.get('next_symbol_index', 0):,}/"
            f"{job.get('total_symbols', 0):,} symbols processed · "
            f"{job.get('downloaded_symbols', 0):,} with candles · "
            f"{job.get('imported_examples', 0):,} new outcomes imported"
        )
    if st.button(
        "⬇️ Download 6 Months & Train Automatically",
        type="primary",
        disabled=not training_symbols or job_status in ("downloading", "training"),
        use_container_width=True,
    ):
        try:
            token_map = get_token_map(training_symbols)
            missing_tokens = sorted(set(training_symbols) - set(token_map))
            state["six_month_training_job"] = {
                "status": "downloading",
                "start_date": training_start.isoformat(),
                "end_date": training_end.isoformat(),
                "symbols": training_symbols,
                "companies": training_companies,
                "token_map": token_map,
                "missing_tokens": missing_tokens,
                "next_symbol_index": 0,
                "total_symbols": len(training_symbols),
                "downloaded_symbols": 0,
                "candles_downloaded": 0,
                "imported_examples": 0,
                "trades_found": 0,
                "errors": [],
            }
            state = persist_model_state(state)
            st.rerun()
        except Exception as exc:
            st.error(f"Could not start historical download: {exc}")

    job = state.get("six_month_training_job") or {}
    if job.get("status") == "downloading":
        symbols = job.get("symbols", [])
        index = int(job.get("next_symbol_index", 0))
        batch = symbols[index:index + TRAIN_BATCH_SIZE]
        progress = st.progress(
            index / max(len(symbols), 1),
            text=f"Angel One historical download: {index:,}/{len(symbols):,} symbols",
        )
        if not batch:
            job["status"] = "training"
            state["six_month_training_job"] = job
            state = persist_model_state(state)
            st.rerun()
        else:
            errors = list(job.get("errors", []))
            downloaded_symbols = int(job.get("downloaded_symbols", 0))
            candles_downloaded = int(job.get("candles_downloaded", 0))
            trades_found = int(job.get("trades_found", 0))
            imported_examples = int(job.get("imported_examples", 0))
            token_map = job.get("token_map", {})
            companies = job.get("companies", {})
            for offset, symbol in enumerate(batch, start=1):
                token = token_map.get(symbol)
                try:
                    if not token:
                        raise RuntimeError("No NSE EQ instrument token found in Angel One instrument master.")
                    candles = download_symbol_history(
                        symbol, token,
                        datetime.fromisoformat(job["start_date"]).date(),
                        datetime.fromisoformat(job["end_date"]).date(),
                    )
                    if candles:
                        downloaded_symbols += 1
                        candles_downloaded += len(candles)
                        trades = backtest_symbol(symbol, companies.get(symbol, symbol), candles)
                        trades_found += len(trades)
                        csv_data = trades_to_csv(trades)
                        if csv_data:
                            state, added = import_backtest_csv(state, csv_data)
                            imported_examples += added
                except Exception as exc:
                    errors.append(f"{symbol}: {str(exc)[:220]}")
                progress.progress(
                    (index + offset) / max(len(symbols), 1),
                    text=f"Processed {symbol} · {index + offset:,}/{len(symbols):,}",
                )
            job.update({
                "next_symbol_index": index + len(batch),
                "downloaded_symbols": downloaded_symbols,
                "candles_downloaded": candles_downloaded,
                "trades_found": trades_found,
                "imported_examples": imported_examples,
                "errors": errors[-300:],
            })
            if job["next_symbol_index"] >= len(symbols):
                job["status"] = "training"
            state["six_month_training_job"] = job
            try:
                state = persist_model_state(state)
            except Exception as exc:
                st.error(f"GitHub backup failed; progress is retained in this browser session: {exc}")
                st.warning("Fix MODEL_GIST_TOKEN write access in Streamlit Secrets, then rerun this page. Do not clear the browser session.")
                st.stop()
            st.rerun()

    job = state.get("six_month_training_job") or {}
    if job.get("status") == "training":
        st.info("Historical scan finished. Checking training sample size and chronological class balance...")
        try:
            eligible_now = sum(
                1 for item in state.get("examples", [])
                if item.get("source") in ("historical_backtest", "manual_verified")
            )
            if eligible_now < 50:
                raise ValueError(
                    f"Only {eligible_now} verified examples are available. At least 50 are required; "
                    "the app will not invent labels for days or stocks without completed strategy trades."
                )
            state = train(state)
            job["status"] = "completed"
            job["trained_model_version"] = state.get("model_version", 0)
            job["training_examples"] = eligible_now
            state["six_month_training_job"] = job
            state = persist_model_state(state)
            st.success(
                f"Six-month scan completed. {job.get('downloaded_symbols', 0):,} symbols returned candles, "
                f"{job.get('candles_downloaded', 0):,} candles downloaded, "
                f"{job.get('trades_found', 0):,} completed strategy trades found, "
                f"{job.get('imported_examples', 0):,} new examples imported. "
                f"Model version {state.get('model_version')} trained and saved."
            )
            st.rerun()
        except Exception as exc:
            job["status"] = "training_error"
            job["training_error"] = str(exc)
            state["six_month_training_job"] = job
            state = persist_model_state(state)
            st.error(f"Automatic training could not complete: {exc}")

    if job.get("status") == "completed":
        st.success(
            f"Latest six-month job completed: {job.get('downloaded_symbols', 0):,} symbols with data · "
            f"{job.get('candles_downloaded', 0):,} candles · {job.get('trades_found', 0):,} trades · "
            f"{job.get('imported_examples', 0):,} newly imported examples."
        )
    elif job.get("status") == "training_error":
        st.error(f"Download completed but training needs attention: {job.get('training_error', 'Unknown error')}")
    if job.get("errors"):
        with st.expander(f"Historical data issues ({len(job['errors'])})"):
            for error in job["errors"]:
                st.write("• " + error)

    st.subheader("Backup and restore")
    raw = backup_bytes(state)
    st.download_button("Download local model backup", raw, "new15_local_model_backup.json", "application/json")
    uploaded = st.file_uploader("Import a model backup", type=["json"])
    if uploaded and st.button("Validate and restore uploaded backup"):
        try:
            restored = restore_bytes(uploaded.getvalue())
            save_state(restored)
            st.success("Backup validated and restored to persistent storage.")
            st.rerun()
        except Exception as exc:
            st.error(f"Restore rejected: {exc}")
else:
    st.warning("Model state is unavailable.")
    st.markdown("Add these Streamlit Secrets to enable durable storage:")
    st.code("MODEL_GIST_ID = \"your-private-gist-id\"\nMODEL_GIST_TOKEN = \"github-token-with-gist-scope\"\nOXIONAI_API_KEY = \"your-oxionai-key\"\nOXIONAI_MODEL = \"model-id-from-oxionai-models\"")
