"""Live run status as a small JSON file on the "status" release, readable while a run is going:
https://github.com/ItchyBoi/podcast-translate/releases/download/status/status.json"""
import json
import sys
import traceback
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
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


def _where() -> list[str]:
    """Where each thread is right now (innermost pipeline/SDK lines), to find hangs."""
    out = []
    for tid, frame in sys._current_frames().items():
        if tid == threading.get_ident():
            continue
        stack = [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_stack(frame)]
        out.append(" > ".join(stack[-4:]))
    return out[:6]


def start_heartbeat(hard_limit_min: float):
    """Every 2 minutes: upload where the run is. After hard_limit_min: record it and exit hard,
    so the workflow still saves paid audio and the feed instead of hanging until GitHub kills it."""
    t0 = time.time()

    def beat():
        while True:
            time.sleep(EVERY)
            mins = (time.time() - t0) / 60
            update(force=True, heartbeat_min=round(mins), where=_where())
            if mins > hard_limit_min:
                update(force=True, stage=f"stopped after {hard_limit_min:.0f} min (hung), continues next run")
                print(f"::error title=Run hung, stopped::{' || '.join(_data.get('where', []))[:900]}", flush=True)
                os._exit(3)

    threading.Thread(target=beat, daemon=True).start()
