"""Import events written by the independent monitor (monitor/monitor.py) into incidents and recovery history.

The monitor writes JSON lines to MONITOR_DIR/events.jsonl without touching the app database, so outages are
recorded even while the API or its database is down. When the API is running again, this module reads the lines it
has not imported yet (byte offset kept in app_settings) and turns them into incidents, recovery events and
notifications. Re-running it never imports a line twice.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..config import get_settings
from ..utils import get_setting, set_setting
from . import monitoring

KEY = "monitor_sync"


def _at(ts) -> datetime:
    return datetime.fromtimestamp(float(ts), timezone.utc).replace(tzinfo=None)


def read_events(limit: int = 100) -> list[dict]:
    p = get_settings().monitor_path / "events.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    out = []
    for ln in reversed(lines):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def sync(db: Session) -> dict:
    p = get_settings().monitor_path / "events.jsonl"
    if not p.exists():
        return {"imported": 0}
    state = get_setting(db, KEY) or {}
    size = p.stat().st_size
    offset = int(state.get("offset", 0))
    if offset > size:                     # file was rotated / recreated
        offset = 0
    with p.open("rb") as f:
        f.seek(offset)
        chunk = f.read()
    end = chunk.rfind(b"\n") + 1          # only complete lines; a half-written line waits for the next sync
    imported = 0
    outage_incident = state.get("open_outage_incident")
    for raw in chunk[:end].splitlines():
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        kind, at, detail = e.get("event"), _at(e.get("ts", 0)), str(e.get("detail", ""))[:300]
        if kind == "outage_detected":
            r = monitoring.record_error(source="monitor", category="server_outage", module="backend",
                                        severity="critical", force_incident=True, occurred_at=at, db=db,
                                        message=f"API stopped answering health checks ({e.get('url', '')}): {detail}")
            outage_incident = r.get("incident_id")
        elif kind in ("restart_succeeded", "recovered"):
            monitoring.record_recovery("process_restart" if kind == "restart_succeeded" else "outage_recovered",
                                       "backend", "recovered", attempts=int(e.get("attempts", 1) or 1), at=at, db=db,
                                       incident_id=outage_incident,
                                       detail=f"{detail} (down about {int(e.get('downtime_s', 0))} s)")
            outage_incident = None
        elif kind in ("restart_failed", "gave_up"):
            monitoring.record_recovery("process_restart", "backend", "failed" if kind == "restart_failed" else
                                       "gave_up", attempts=int(e.get("attempts", 1) or 1), at=at, db=db,
                                       incident_id=outage_incident, detail=detail)
        imported += 1
    set_setting(db, KEY, {"offset": offset + end, "open_outage_incident": outage_incident,
                          "synced_at": datetime.now(timezone.utc).isoformat()})
    return {"imported": imported}
