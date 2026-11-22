import json
import os
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
filename = "new15_local_model_backup.json"
token = os.environ["MODEL_GIST_TOKEN"]
gist_id = os.environ["MODEL_GIST_ID"]
telegram_token = os.environ["TELEGRAM_BOT_TOKEN"]
chat_id = os.environ["TELEGRAM_CHAT_ID"]
headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
response = requests.get(f"https://api.github.com/gists/{gist_id}", headers=headers, timeout=30)
response.raise_for_status()
item = response.json().get("files", {}).get(filename)
if not item or not item.get("content"):
    raise SystemExit("Private Gist has no saved local model backup yet.")
backup = item["content"].encode("utf-8")
state = json.loads(backup)
with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as handle:
    handle.write(backup)
    path = handle.name
try:
    caption = (f"NEW-15 local ML/DL backup · {datetime.now(IST):%Y-%m-%d %H:%M IST}\n"
              f"Model version: {state.get('model_version', 0)} · "
              f"Resolved examples: {len(state.get('examples', []))} · "
              f"Trained: {'yes' if state.get('trained') else 'not yet'}")
    with open(path, "rb") as document:
        sent = requests.post(f"https://api.telegram.org/bot{telegram_token}/sendDocument",
            data={"chat_id": chat_id, "caption": caption},
            files={"document": (filename, document, "application/json")}, timeout=60)
    sent.raise_for_status()
    result = sent.json()
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram rejected the backup."))
finally:
    os.unlink(path)
