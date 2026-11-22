import streamlit as st

from ml_learning import add_outcome, backup_bytes, import_backtest_csv, load_state, restore_bytes, save_state, train

st.set_page_config(page_title="Local ML/DL Model Lab", page_icon="🧠", layout="wide")
st.title("🧠 Local ML / Deep Learning Model Lab")
st.caption("A lightweight neural network runs inside the Streamlit app process. Model state is persisted to a private GitHub Gist because Community Cloud local files are ephemeral.")

try:
    state = load_state()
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
            save_state(restored)
            st.success("Backup validated and restored. Reloading Model Lab.")
            st.rerun()
        except Exception as exc:
            st.error(f"Backup restore failed: {exc}")
    st.divider()
    st.caption("Only use this if you do not have a valid backup: it replaces the unreadable Gist model file with a fresh empty state. Previous training examples and weights in that file will no longer be available from the current Gist revision.")
    if st.button("Replace unreadable Gist file with a fresh empty model", type="secondary"):
        try:
            save_state({"schema_version": 1, "feature_version": 1, "model_version": 0,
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
            state = save_state(state)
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
            state = save_state(state)
            st.success(f"Imported {imported_count} new historical outcomes. Existing examples were preserved.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not import backtest outcomes: {exc}")

    st.subheader("Train local neural network")
    st.caption("Training requires 50+ examples with both classes. The latest 20% by recorded date is held out for validation.")
    if st.button("Train / retrain model", disabled=eligible_examples < 50):
        try:
            state = train(state)
            state = save_state(state)
            st.success("Model training completed and new version persisted.")
            st.rerun()
        except Exception as exc:
            st.error(f"Training failed: {exc}")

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
