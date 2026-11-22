import base64
import json
import os
from datetime import datetime, timezone

import numpy as np
import requests

GIST_FILENAME = "new15_local_model_backup.json"
FEATURE_VERSION = 1
INPUT_SIZE = 80
HIDDEN_1 = 48
HIDDEN_2 = 24


def _secret(name, default=""):
    try:
        import streamlit as st
        value = st.secrets.get(name, default)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.getenv(name, default)


def _empty_state():
    return {"schema_version": 1, "feature_version": FEATURE_VERSION, "model_version": 0,
            "trained": False, "weights": None, "examples": [], "predictions": [],
            "feedback": [], "metrics": {}, "updated_at": None}


def _gist_request(method, payload=None):
    token = _secret("MODEL_GIST_TOKEN")
    gist_id = _secret("MODEL_GIST_ID")
    if not token or not gist_id:
        raise RuntimeError("Configure MODEL_GIST_TOKEN and MODEL_GIST_ID in Streamlit Secrets to enable persistent private model storage.")
    response = requests.request(method, f"https://api.github.com/gists/{gist_id}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json=payload, timeout=25)
    if not response.ok:
        detail = response.text.strip().replace("\\n", " ")[:1200]
        if response.status_code == 403:
            raise RuntimeError(
                "GitHub rejected the Gist write (HTTP 403). Check that MODEL_GIST_TOKEN "
                "belongs to the Gist owner and has Gists read/write permission "
                "(classic token: gist scope; fine-grained token: Gists read and write). "
                "GitHub response: " + (detail or "No response body")
            )
        raise RuntimeError(
            f"GitHub Gist API request failed (HTTP {response.status_code}): "
            + (detail or "No response body")
        )
    if not response.text or not response.text.strip():
        raise RuntimeError(f"GitHub Gist API returned an empty response (HTTP {response.status_code}). Check MODEL_GIST_ID and MODEL_GIST_TOKEN.")
    try:
        data = response.json()
    except ValueError as exc:
        detail = response.text.strip().replace("\\n", " ")[:300]
        raise RuntimeError(f"GitHub Gist API returned non-JSON content (HTTP {response.status_code}): {detail or 'empty body'}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("GitHub Gist API returned an unexpected response format.")
    return data


def load_state():
    if not _secret("MODEL_GIST_TOKEN") or not _secret("MODEL_GIST_ID"):
        return _empty_state()
    gist = _gist_request("GET")
    item = gist.get("files", {}).get(GIST_FILENAME)
    if not item:
        return _empty_state()
    if item.get("truncated"):
        raise RuntimeError("The saved model Gist file is truncated by GitHub. Download the backup from Model Lab and restore a smaller valid JSON backup.")
    content = item.get("content", "")
    if not isinstance(content, str) or not content.strip():
        return _empty_state()
    try:
        state = json.loads(content.lstrip("\\ufeff"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"The Gist file {GIST_FILENAME} is not valid JSON (line {exc.lineno}, column {exc.colno}). Replace it with a valid Model Lab JSON backup.") from exc
    if not isinstance(state, dict):
        raise ValueError("The saved model backup must contain a JSON object.")
    if state.get("schema_version") != 1 or state.get("feature_version") != FEATURE_VERSION:
        raise ValueError("The saved model backup uses an unsupported schema or feature version.")
    return state


def reset_persistent_state():
    """Explicitly replace the configured Gist model file with a fresh empty state."""
    return save_state(_empty_state())


def save_state(state):
    state = dict(state)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _gist_request("PATCH", {"files": {GIST_FILENAME: {"content": json.dumps(state, separators=(",", ":"), allow_nan=False)}}})
    return state


def candle_features(candles):
    rows = list(candles or [])[-16:]
    values = np.zeros((16, 5), dtype=np.float64)
    if not rows:
        return values.reshape(-1).tolist()
    closes = [float(x.get("close", 0) or 0) for x in rows]
    scale = max(abs(closes[-1]), 1e-9)
    offset = 16 - len(rows)
    for i, candle in enumerate(rows):
        o, h, l, c = [float(candle.get(k, 0) or 0) for k in ("open", "high", "low", "close")]
        v = max(float(candle.get("volume", 0) or 0), 0)
        values[offset+i] = [(o/scale)-1, (h/scale)-1, (l/scale)-1, (c/scale)-1,
                            np.log1p(v)/20]
    return values.reshape(-1).tolist()


def _payload_features(strategy, payload, candles=None):
    base = candle_features(candles or payload.get("candles", []))
    numeric_keys = ("eligibility_candle_gain_pct", "quality_score", "relative_breakout_volume",
                    "entry_level", "invalidation_level", "target_2r_reference",
                    "support_level", "rejection_low", "structure_shift_close", "breakout_level",
                    "retest_low", "retest_close", "first_close", "second_close",
                    "range_low", "range_high", "entry", "stop", "target")
    extras = []
    for key in numeric_keys:
        try:
            value = float(payload.get(key, 0) or 0)
            if not np.isfinite(value):
                value = 0
        except (TypeError, ValueError):
            value = 0
        if key in ("entry_level", "invalidation_level", "target_2r_reference", "support_level",
                   "rejection_low", "structure_shift_close", "breakout_level", "retest_low",
                   "retest_close", "first_close", "second_close", "range_low", "range_high", "entry", "stop", "target"):
            reference = float(payload.get("entry_level") or payload.get("entry") or 0)
            value = (value / reference - 1) if reference else 0
        extras.append(float(np.clip(value, -10, 10)))
    strategy_id = {"strategy_1": 0.0, "strategy_2": 0.5, "strategy_3": 1.0}.get(str(strategy).lower(), 0.0)
    return np.asarray(base + extras + [strategy_id], dtype=np.float64)


def _forward(x, weights):
    z1 = np.tanh(x @ np.asarray(weights["w1"]) + np.asarray(weights["b1"]))
    z2 = np.tanh(z1 @ np.asarray(weights["w2"]) + np.asarray(weights["b2"]))
    logits = z2 @ np.asarray(weights["w3"]) + np.asarray(weights["b3"])
    logits -= np.max(logits, axis=1, keepdims=True)
    exp = np.exp(logits)
    return z1, z2, exp / np.sum(exp, axis=1, keepdims=True)


def predict(state, strategy, payload, candles=None):
    if not state.get("trained") or not state.get("weights"):
        return {"available": False, "reason": "Local neural network needs at least 50 validated outcome examples."}
    x = _payload_features(strategy, payload, candles).reshape(1, -1)
    scaler = state.get("scaler")
    if scaler:
        x = (x - np.asarray(scaler["mean"])) / np.asarray(scaler["scale"])
    _, _, probabilities = _forward(x, state["weights"])
    return {"available": True, "class": "positive" if probabilities[0, 1] >= .5 else "non_positive",
            "probability_positive": round(float(probabilities[0, 1]), 4),
            "model_version": state.get("model_version", 0)}


def add_outcome(state, strategy, payload, outcome_r, candles=None, symbol="", prediction_id="", source="manual_verified"):
    outcome = float(outcome_r)
    if not np.isfinite(outcome):
        raise ValueError("Outcome R must be a finite number.")
    example = {"strategy": str(strategy), "features": _payload_features(strategy, payload, candles).tolist(),
               "label": int(outcome > 0), "outcome_r": outcome, "symbol": str(symbol),
               "prediction_id": str(prediction_id), "source": str(source), "recorded_at": datetime.now(timezone.utc).isoformat()}
    state.setdefault("examples", []).append(example)
    state["examples"] = state["examples"][-500:]
    return state


def train(state, epochs=180, learning_rate=.008):
    examples = sorted([item for item in state.get("examples", []) if item.get("source") in ("historical_backtest", "manual_verified")], key=lambda item: item.get("recorded_at", ""))
    if len(examples) < 50 or len({int(x["label"]) for x in examples}) < 2:
        raise ValueError("Training requires at least 50 resolved examples and both outcome classes.")
    x = np.asarray([e["features"] for e in examples], dtype=np.float64)
    y = np.asarray([int(e["label"]) for e in examples], dtype=np.int64)
    if x.ndim != 2 or x.shape[1] != INPUT_SIZE + 20 or not np.isfinite(x).all():
        raise ValueError("Training feature shape mismatch or non-finite features.")
    split = min(max(int(len(examples) * .8), 1), len(examples) - 1)
    x_train, x_test = x[:split], x[split:]
    y_train, y_test = y[:split], y[split:]
    if len(np.unique(y_train)) < 2 or len(np.unique(y_test)) < 2:
        raise ValueError("Chronological 80/20 split needs both outcome classes in both sets. Collect more dates and balanced outcomes.")
    feature_mean = x_train.mean(axis=0)
    feature_scale = x_train.std(axis=0)
    feature_scale[feature_scale < 1e-6] = 1.0
    x_train = (x_train - feature_mean) / feature_scale
    x_test = (x_test - feature_mean) / feature_scale
    rng = np.random.default_rng(42)
    n, d = x_train.shape
    w = {"w1": rng.normal(0, .08, (d, HIDDEN_1)), "b1": np.zeros(HIDDEN_1), "w2": rng.normal(0, .08, (HIDDEN_1, HIDDEN_2)), "b2": np.zeros(HIDDEN_2), "w3": rng.normal(0, .08, (HIDDEN_2, 2)), "b3": np.zeros(2)}
    y_one = np.eye(2)[y_train]
    for _ in range(int(epochs)):
        z1, z2, probs = _forward(x_train, w)
        dz3 = (probs-y_one)/n
        dw3, db3 = z2.T @ dz3, dz3.sum(axis=0)
        dz2 = (dz3 @ w["w3"].T) * (1-z2*z2)
        dw2, db2 = z1.T @ dz2, dz2.sum(axis=0)
        dz1 = (dz2 @ w["w2"].T) * (1-z1*z1)
        dw1, db1 = x_train.T @ dz1, dz1.sum(axis=0)
        for key, grad in (("w1",dw1),("b1",db1),("w2",dw2),("b2",db2),("w3",dw3),("b3",db3)):
            w[key] -= learning_rate * grad
    _, _, train_probs = _forward(x_train, w)
    _, _, test_probs = _forward(x_test, w)
    train_pred, test_pred = train_probs.argmax(axis=1), test_probs.argmax(axis=1)
    recalls = [float((test_pred[y_test == label] == label).mean()) for label in (0, 1)]
    state["scaler"] = {"mean": feature_mean.tolist(), "scale": feature_scale.tolist()}
    state["weights"] = {k: np.asarray(v).tolist() for k, v in w.items()}
    state["trained"] = True
    state["model_version"] = int(state.get("model_version", 0)) + 1
    state["metrics"] = {"samples_total": len(examples), "training_samples": len(y_train), "validation_samples": len(y_test), "training_accuracy": round(float((train_pred == y_train).mean()), 4), "validation_accuracy": round(float((test_pred == y_test).mean()), 4), "validation_balanced_accuracy": round(float(np.mean(recalls)), 4), "split": "chronological 80/20", "epochs": int(epochs), "trained_at": datetime.now(timezone.utc).isoformat(), "warning": "Single holdout only; run multi-date walk-forward tests with fees and slippage before relying on predictions."}
    return state


def import_backtest_csv(state, raw_csv):
    import csv
    import io
    reader = csv.DictReader(io.StringIO(raw_csv.decode("utf-8-sig") if isinstance(raw_csv, bytes) else raw_csv))
    required = {"date", "symbol", "strategy", "signal_time", "realized_r", "signal_candles"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        raise ValueError("CSV lacks signal_candles. Run the updated historical backtest first.")
    mapping = {"Strategy 1 · Opening Range": "strategy_1", "Strategy 2 · Fibonacci Reversal": "strategy_2", "Strategy 3 · Price Action Reversal": "strategy_3", "Strategy 3 · Bullish Reversal": "strategy_3"}
    existing = {e.get("source_key") for e in state.get("examples", []) if e.get("source_key")}
    added = 0
    for row in reader:
        strategy = mapping.get(row.get("strategy", ""))
        if not strategy:
            continue
        key = "|".join((row.get("date", ""), row.get("symbol", ""), strategy, row.get("signal_time", "")))
        if key in existing:
            continue
        try:
            candles = json.loads(row.get("signal_candles") or "[]")
            outcome = float(row["realized_r"])
            if len(candles) == 0 or not np.isfinite(outcome):
                continue
            payload = {"eligibility_candle_gain_pct": float(row.get("eligibility_15m_gain_pct") or 0), "quality_score": float(row.get("quality_score") or 0), "relative_breakout_volume": float(row.get("relative_breakout_volume") or 0), "entry": float(row.get("entry") or 0), "stop": float(row.get("stop") or 0), "target": float(row.get("target") or 0), "support_level": float(row.get("support_level") or 0), "rejection_low": float(row.get("rejection_low") or 0), "breakout_level": float(row.get("breakout_level") or 0), "retest_low": float(row.get("rejection_low") or 0), "retest_close": float(row.get("entry") or 0)}
            state = add_outcome(state, strategy, payload, outcome, candles=candles, symbol=row.get("symbol", ""), source="historical_backtest")
            state["examples"][-1]["source"] = "historical_backtest"
            state["examples"][-1]["source_key"] = key
            state["examples"][-1]["recorded_at"] = row["date"] + "T" + row["signal_time"] + ":00+05:30"
            existing.add(key)
            added += 1
        except (TypeError, ValueError, json.JSONDecodeError, KeyError):
            continue
    return state, added


def backup_bytes(state):
    return json.dumps(state, indent=2, allow_nan=False).encode("utf-8")


def restore_bytes(raw):
    state = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    if state.get("schema_version") != 1 or state.get("feature_version") != FEATURE_VERSION:
        raise ValueError("Unsupported or incompatible model backup.")
    examples = state.get("examples", [])
    if not isinstance(examples, list) or len(examples) > 200000:
        raise ValueError("Invalid backup training examples.")
    for example in examples:
        if len(example.get("features", [])) != INPUT_SIZE + 20 or example.get("label") not in (0, 1):
            raise ValueError("Backup contains an invalid training example.")
    return state


def review_with_oxion(state, strategy, payload, local_prediction):
    api_key = _secret("OXIONAI_API_KEY")
    if not api_key:
        return {"enabled": False, "reason": "OXIONAI_API_KEY is not configured."}
    model = _secret("OXIONAI_MODEL", "oxionai")
    prompt = {"role": "user", "content": json.dumps({
        "task": "Review this local price-action model prediction. Do not invent missing market facts. Return JSON with assessment, concerns, missing_evidence, and feedback_label. Your feedback is advisory, not ground truth.",
        "strategy": strategy, "signal_evidence": payload, "local_prediction": local_prediction,
        "instruction": "Do not modify strategy rules. Do not claim certainty. feedback_label must be positive, non_positive, or uncertain."
    }, default=str)}
    response = requests.post("https://oxionai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "messages": [prompt], "temperature": .1,
              "response_format": {"type": "json_object"}}, timeout=35)
    response.raise_for_status()
    body = response.json()
    content = body["choices"][0]["message"]["content"]
    try:
        feedback = json.loads(content)
    except (TypeError, ValueError):
        feedback = {"assessment": str(content)[:3000], "feedback_label": "uncertain"}
    record = {"strategy": strategy, "local_prediction": local_prediction, "oxion_feedback": feedback,
              "recorded_at": datetime.now(timezone.utc).isoformat(), "validated": False}
    state.setdefault("feedback", []).append(record)
    state["feedback"] = state["feedback"][-500:]
    return {"enabled": True, "feedback": feedback}



def enrich_signal_with_models(alert, strategy, candles=None):
    """Attach advisory local probability and optional OxionAI critique without changing signal validity."""
    try:
        state = load_state()
        payload = alert.get("payload", alert) if isinstance(alert, dict) else {}
        local = predict(state, strategy, payload, candles)
        alert["local_model_prediction"] = local
        if local.get("available"):
            try:
                external = review_with_oxion(state, strategy, payload, local)
                alert["oxionai_review"] = external
                if external.get("enabled"):
                    save_state(state)
            except Exception as exc:
                alert["oxionai_review"] = {"enabled": False, "error": str(exc)[:300]}
    except Exception as exc:
        alert["local_model_prediction"] = {"available": False, "reason": str(exc)[:300]}
    return alert
