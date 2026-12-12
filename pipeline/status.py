"""Live run status as a small JSON file on the "status" release, readable while a run is going:
https://github.com/ItchyBoi/podcast-translate/releases/download/status/status.json"""
import json
import os
import subprocess
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config

_data = {"started": datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d %H:%M")}
_last = 0.0
_lock = threading.Lock()
EVERY = 120  # seconds between uploads


def update(force=False, **kw):
    """Merge kw into the status and upload it at most every two minutes (or now if force)."""
    global _last
    with _lock:
        _data.update(kw)
        _data["updated"] = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%H:%M:%S")
        if not os.environ.get("GH_TOKEN") or (not force and time.time() - _last < EVERY):
            return
        _last = time.time()
        body = json.dumps(_data, ensure_ascii=False, indent=1)
    if force:  # stage changes: upload right away, so the last status is never lost when the run ends
        _upload(body)
    else:
        threading.Thread(target=_upload, args=(body,), daemon=True).start()


def _upload(body):
    try:
        path = config.ROOT / "work" / "status.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        r = subprocess.run(["gh", "release", "upload", "status", str(path), "--clobber", "--repo", config.REPO],
                           capture_output=True, timeout=60)
        if r.returncode != 0:
            subprocess.run(["gh", "release", "create", "status", str(path), "--title", "Live status",
                            "--notes", "Progress of the current or last run", "--repo", config.REPO],
                           capture_output=True, timeout=60)
    except Exception as e:
        print(f"[status] upload failed: {e}")
