"""Error detection, classification, incident grouping and recovery history.

* Every request gets a correlation id (X-Request-ID) that appears in logs, error responses and error events.
* Unhandled backend exceptions, frontend render errors, API failures seen by browsers, AI and Google failures are
  stored as sanitized ErrorEvents. Events with the same fingerprint (source + category + module + normalised message
  + raising frame) are grouped into ONE Incident, so a recurring failure never creates duplicate technical tickets.
* If the database itself is failing, events are appended to a JSON-lines file in MONITOR_DIR and imported later.
* Nothing here retries writes, changes records or deletes data: it only observes and records.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import re
import threading
import time
import traceback
from collections import deque
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import APP_VERSION, get_settings
from ..models import ErrorEvent, Incident, IncidentNote, RecoveryEvent, utcnow
from . import notify, sanitize

log = logging.getLogger("qr_intelliscan.monitoring")
request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
STARTED_AT = time.time()
STARTED_AT_UTC = utcnow()

# --------------------------------------------------------------------------- request metrics (in memory, 1 hour)
_metrics: deque = deque(maxlen=50000)          # (monotonic, group, status, ms)
_metrics_lock = threading.Lock()
_SKIP_METRICS = ("/api/health", "/api/support/client-errors", "/api/support/notifications/unread")


def path_group(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[0] == "api":
        return "/api/" + parts[1]
    return "/" + (parts[0] if parts else "")


def record_request(path: str, status: int, ms: float) -> None:
    if path.startswith(_SKIP_METRICS) or not path.startswith("/api/"):
        return
    with _metrics_lock:
        _metrics.append((time.monotonic(), path_group(path), status, ms))


def _pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, int(round(p * (len(values) - 1))))], 1)


def metrics(window_s: int = 3600) -> dict:
    """Measured API response times and error rates for the last `window_s` seconds (since start if shorter)."""
    now = time.monotonic()
    with _metrics_lock:
        rows = [r for r in _metrics if now - r[0] <= window_s]
    groups: dict[str, list] = {}
    for _, g, st, ms in rows:
        groups.setdefault(g, []).append((st, ms))
    total = len(rows)
    errors5 = sum(1 for r in rows if r[2] >= 500)
    recent = [r for r in rows if now - r[0] <= 900]
    recent5 = sum(1 for r in recent if r[2] >= 500)
    return {
        "window_s": min(window_s, int(time.time() - STARTED_AT)),
        "requests": total,
        "server_errors": errors5,
        "client_errors": sum(1 for r in rows if 400 <= r[2] < 500),
        "error_rate_pct": round(100 * errors5 / total, 2) if total else None,
        "error_rate_15m_pct": round(100 * recent5 / len(recent), 2) if recent else None,
        "requests_15m": len(recent),
        "p50_ms": _pct([r[3] for r in rows], 0.5),
        "p95_ms": _pct([r[3] for r in rows], 0.95),
        "by_endpoint": sorted(({"group": g, "requests": len(v), "errors": sum(1 for s, _ in v if s >= 500),
                                "p50_ms": _pct([m for _, m in v], 0.5), "p95_ms": _pct([m for _, m in v], 0.95)}
                               for g, v in groups.items()), key=lambda x: -x["requests"])[:15],
    }


# --------------------------------------------------------------------------- classification
MODULE_BY_PREFIX = [
    ("/api/attendance", "attendance"), ("/api/assessments", "assessments"), ("/api/rooms", "rooms"),
    ("/api/collect", "onboarding"), ("/api/employees/import", "onboarding"), ("/api/employees", "employees"),
    ("/api/users", "accounts"), ("/api/auth", "login"), ("/api/qr", "qr"), ("/api/public/qr", "qr"),
    ("/api/public/forms", "onboarding"), ("/api/public", "public_profile"), ("/api/company", "company"),
    ("/api/ai", "ai"), ("/api/help", "help"), ("/api/support", "help"), ("/api/system", "monitoring"),
    ("/api/settings", "settings"), ("/api/dashboard", "dashboard"), ("/api/reports", "reports"),
]
MODULES = ("attendance", "gps", "qr", "assessments", "timers", "rooms", "onboarding", "employees", "accounts",
           "login", "google", "id_cards", "public_profile", "company", "ai", "help", "monitoring", "settings",
           "dashboard", "reports", "frontend", "backend", "database", "storage", "general")


def module_for_path(path: str | None) -> str:
    p = path or ""
    for prefix, mod in MODULE_BY_PREFIX:
        if p.startswith(prefix):
            return mod
    return "backend" if p.startswith("/api") else "frontend"


def classify_exception(exc: BaseException, path: str | None) -> tuple[str, str, str]:
    """(category, module, severity) for an unhandled backend exception."""
    module = module_for_path(path)
    name = type(exc).__name__
    if isinstance(exc, (OperationalError, DBAPIError)) or "sqlite" in name.lower():
        return "database", "database" if module in ("backend",) else module, "critical"
    if isinstance(exc, SQLAlchemyError):
        return "database", module, "high"
    if name == "AIError":
        return ("ai_quota" if getattr(exc, "status_code", 0) == 429 else "ai"), "ai", "medium"
    if name == "SheetsError":
        return "google_sheets", "google", "medium"
    if isinstance(exc, (TimeoutError,)):
        return "timeout", module, "high"
    if module == "qr" or "qrcode" in "".join(traceback.format_tb(exc.__traceback__))[-2000:]:
        return "qr_generation", "qr", "high"
    if module == "assessments" and path and "/answer" in path:
        return "assessment_submission", module, "high"
    if module == "attendance":
        return "attendance_processing", module, "high"
    return "backend_exception", module, "high"


_NUM = re.compile(r"\b\d+(\.\d+)?\b|0x[0-9a-f]+|[0-9a-f]{12,}", re.I)
_QUOTED = re.compile(r"'[^']{0,80}'|\"[^\"]{0,80}\"")


def fingerprint(source: str, category: str, module: str, message: str, stack: str | None) -> str:
    norm = _QUOTED.sub("'?'", _NUM.sub("#", (message or "").lower()))[:300]
    frame = ""
    if stack:
        frames = re.findall(r'File "([^"]+)", line \d+, in (\S+)', stack) or re.findall(r"at (\S+)", stack)
        if frames:
            last = frames[-1]
            frame = "|".join(last) if isinstance(last, tuple) else last
            frame = re.sub(r".*/(app|src)/", r"\1/", frame)
    return hashlib.sha256(f"{source}|{category}|{module}|{norm}|{frame}".encode()).hexdigest()[:40]


# Error kinds that open an incident only when they repeat (one slow request is not an incident).
THRESHOLDS = {                     # category -> (occurrences, within seconds)
    "network": (3, 900), "timeout": (3, 900), "http_502": (3, 900), "http_503": (3, 900), "http_504": (3, 900),
    "ai": (3, 1800), "ai_quota": (3, 1800), "google_sheets": (3, 1800), "client_http_500": (2, 900), "frontend_error": (3, 900),
}
SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}


def _title(category: str, module: str, message: str) -> str:
    label = {"database": "Database failure", "backend_exception": "Server error", "frontend_render": "Screen failed "
             "to render", "network": "Server unreachable from browsers", "timeout": "Requests timing out",
             "ai": "AI provider failures", "ai_quota": "AI free-tier quota reached", "google_sheets": "Google "
             "Sheets integration failure", "qr_generation": "QR generation failure", "assessment_submission":
             "Assessment answer submission error", "attendance_processing": "Attendance processing error",
             "server_outage": "API server outage", "recovery_failed": "Automatic recovery failed",
             "frontend_error": "Browser script error"}.get(category, category.replace("_", " ").capitalize())
    return f"{label} · {module} · {message[:90]}"


def _attach_incident(db: Session, ev: ErrorEvent, *, force: bool = False) -> Incident | None:
    """Group the event into an incident (create, update or reopen). Returns the incident when one applies."""
    inc = db.scalar(select(Incident).where(Incident.fingerprint == ev.fingerprint).order_by(Incident.id.desc()))
    if inc is None:
        need, within = (1, 0) if force else THRESHOLDS.get(ev.category, (1, 0))
        if need > 1:
            since = utcnow() - timedelta(seconds=within)
            n = db.scalar(select(func.count(ErrorEvent.id)).where(ErrorEvent.fingerprint == ev.fingerprint,
                                                                  ErrorEvent.occurred_at >= since)) or 0
            if n < need:
                return None
        inc = Incident(number="pending", fingerprint=ev.fingerprint, title=_title(ev.category, ev.module, ev.message),
                       category=ev.category, module=ev.module, severity=ev.severity, source=ev.source,
                       occurrences=0, first_seen=ev.occurred_at, last_seen=ev.occurred_at,
                       affected_versions=[ev.app_version] if ev.app_version else [])
        db.add(inc)
        db.flush()
        inc.number = f"INC-{inc.id:04d}"
        # earlier events with the same fingerprint (below the threshold) belong to it as well
        for old in db.scalars(select(ErrorEvent).where(ErrorEvent.fingerprint == ev.fingerprint,
                                                       ErrorEvent.incident_id.is_(None))):
            old.incident_id = inc.id
            inc.occurrences += 1
        db.add(IncidentNote(incident_id=inc.id, kind="system", body=f"Detected automatically from {ev.source} "
                            f"errors (request {ev.request_id or 'n/a'})."))
        if SEVERITY_ORDER.get(inc.severity, 1) >= 2:
            notify.send(db, notify.incident_watchers(db), "incident.created",
                        f"{'Critical' if inc.severity == 'critical' else 'New'} incident {inc.number}", inc.title,
                        f"/system/incidents/{inc.id}")
    elif inc.status in ("resolved", "closed", "fixed_pending_verification"):
        previous = inc.status
        inc.status, inc.reopen_count = "reopened", inc.reopen_count + 1
        inc.resolved_at = inc.closed_at = None
        db.add(IncidentNote(incident_id=inc.id, kind="status", body=f"Reopened automatically: the same error "
                            f"occurred again after the incident was {previous.replace('_', ' ')} (version "
                            f"{ev.app_version}, request {ev.request_id or 'n/a'})."))
        notify.send(db, [inc.assignee_id] + notify.incident_watchers(db), "incident.reopened",
                    f"Incident {inc.number} came back", inc.title, f"/system/incidents/{inc.id}")
    if ev.incident_id != inc.id:
        ev.incident_id = inc.id
        inc.occurrences += 1
    inc.last_seen = max(inc.last_seen or ev.occurred_at, ev.occurred_at)
    if SEVERITY_ORDER.get(ev.severity, 1) > SEVERITY_ORDER.get(inc.severity, 1):
        inc.severity = ev.severity
    if ev.app_version and ev.app_version not in (inc.affected_versions or []):
        inc.affected_versions = [*(inc.affected_versions or []), ev.app_version][-10:]
    return inc


# --------------------------------------------------------------------------- recording
def _pending_file() -> Path:
    return get_settings().monitor_path / "pending-app-errors.jsonl"


_file_lock = threading.Lock()


def record_error(*, source: str, category: str, module: str, message: str, severity: str = "medium",
                 stack: str | None = None, status_code: int | None = None, method: str | None = None,
                 path: str | None = None, request_id: str | None = None, user=None, user_role: str | None = None,
                 app_version: str | None = None, force_incident: bool = False, db: Session | None = None,
                 occurred_at=None, group_key: str | None = None) -> dict:
    """Store one sanitized error event and group it. Never raises (monitoring must not break the request).
    `group_key` replaces the message when grouping, for events whose wording varies but whose cause is the same."""
    from ..database import SessionLocal

    row = dict(source=source[:16], category=category[:32], module=(module if module in MODULES else "general"),
               severity=severity if severity in SEVERITY_ORDER else "medium", status_code=status_code,
               method=(method or None) and method[:8], path=sanitize.route(path),
               message=sanitize.text(message, 500) or "(no message)", stack=sanitize.stack(stack),
               request_id=(request_id or request_id_var.get()), app_version=(app_version or APP_VERSION)[:32],
               user_id=getattr(user, "id", None), user_role=user_role or getattr(user, "role", None))
    row["fingerprint"] = fingerprint(row["source"], row["category"], row["module"], group_key or row["message"],
                                     None if group_key else row["stack"])
    own = db is None
    try:
        s = db or SessionLocal()
        try:
            ev = ErrorEvent(occurred_at=occurred_at or utcnow(), **row)
            s.add(ev)
            s.flush()
            inc = _attach_incident(s, ev, force=force_incident)
            if own:
                s.commit()
            return {"id": ev.id, "incident": inc.number if inc else None, "incident_id": inc.id if inc else None,
                    "fingerprint": row["fingerprint"]}
        finally:
            if own:
                s.close()
    except Exception as exc:                    # the database itself may be the problem: keep the event on disk
        log.error("Could not store error event in the database (%s); kept in %s", type(exc).__name__,
                  _pending_file().name)
        try:
            with _file_lock, _pending_file().open("a", encoding="utf-8") as f:
                f.write(json.dumps({**row, "occurred_at": utcnow().isoformat(), "force": force_incident}) + "\n")
        except OSError:
            pass
        return {"id": None, "incident": None, "incident_id": None, "fingerprint": row["fingerprint"],
                "stored": "file"}


def record_recovery(kind: str, component: str, outcome: str, *, attempts: int = 1, detail: str | None = None,
                    incident_id: int | None = None, db: Session | None = None, at=None) -> None:
    from ..database import SessionLocal
    own = db is None
    try:
        s = db or SessionLocal()
        try:
            s.add(RecoveryEvent(at=at or utcnow(), kind=kind[:32], component=component[:32], outcome=outcome[:16],
                                attempts=attempts,
                                detail=sanitize.text(detail, 500) if detail else None, incident_id=incident_id))
            if outcome != "recovered":
                # One incident per mechanism and component: "restart failed" then "gave up" for the same outage
                # are occurrences of the same problem, not two incidents.
                ev = record_error(source="backend", category="recovery_failed", module=component if component in
                                  MODULES else "backend", severity="high", force_incident=True, db=s,
                                  message=f"Automatic recovery ({kind}) {outcome} after {attempts} attempt(s): "
                                          f"{detail or ''}", group_key=f"recovery failed {kind} {component}")
                inc = s.get(Incident, ev["incident_id"]) if ev.get("incident_id") else None
                if inc and (inc.occurrences <= 1 or inc.status == "reopened" or outcome == "gave_up"):
                    notify.send(s, notify.incident_watchers(s), "recovery.failed", f"Automatic recovery failed: "
                                f"{component}", f"{kind} {outcome} after {attempts} attempt(s). Incident "
                                f"{ev['incident']}.", f"/system/incidents/{ev['incident_id']}")
            if own:
                s.commit()
        finally:
            if own:
                s.close()
    except Exception:
        log.exception("Could not store recovery event")


def import_pending(db: Session) -> int:
    """Import error events that were written to disk while the database was unavailable."""
    p = _pending_file()
    if not p.exists():
        return 0
    with _file_lock:
        lines = p.read_text(encoding="utf-8").splitlines()
        p.unlink()
    n = 0
    for ln in lines:
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        force = row.pop("force", False)
        at = row.pop("occurred_at", None)
        ev = ErrorEvent(**{k: v for k, v in row.items() if hasattr(ErrorEvent, k)})
        if at:
            from datetime import datetime
            ev.occurred_at = datetime.fromisoformat(at)
        db.add(ev)
        db.flush()
        _attach_incident(db, ev, force=force)
        n += 1
    return n


def purge_old(db: Session) -> dict:
    """Retention: error events and health samples older than ERROR_RETENTION_DAYS (incidents are kept)."""
    from sqlalchemy import delete

    from ..models import HealthSample
    days = max(1, get_settings().error_retention_days)
    cut = utcnow() - timedelta(days=days)
    a = db.execute(delete(ErrorEvent).where(ErrorEvent.occurred_at < cut)).rowcount
    b = db.execute(delete(HealthSample).where(HealthSample.at < utcnow() - timedelta(days=min(days, 14)))).rowcount
    return {"error_events": a, "health_samples": b}


# --------------------------------------------------------------------------- structured logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
               "logger": record.name, "request_id": getattr(record, "request_id", None) or request_id_var.get(),
               "msg": sanitize.text(record.getMessage(), 2000)}
        if record.exc_info:
            out["exc"] = sanitize.stack(self.formatException(record.exc_info))
        return json.dumps(out, ensure_ascii=False)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get() or "-"
        return True


def configure_logging() -> None:
    from logging.handlers import RotatingFileHandler
    root = logging.getLogger()
    if any(getattr(h, "_qris_json", False) for h in root.handlers):
        return
    try:
        fh = RotatingFileHandler(get_settings().log_path / "app.jsonl", maxBytes=5 * 1024 * 1024, backupCount=5,
                                 encoding="utf-8")
    except OSError:
        return
    fh._qris_json = True
    fh.setLevel(logging.INFO)
    fh.setFormatter(JsonFormatter())
    fh.addFilter(RequestIdFilter())
    root.addHandler(fh)


def read_log_tail(limit: int = 200, level: str | None = None) -> list[dict]:
    """Last log lines (already sanitized when written; sanitized again on the way out)."""
    p = get_settings().log_path / "app.jsonl"
    if not p.exists():
        return []
    with p.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 400_000))
        chunk = f.read().decode("utf-8", "replace").splitlines()[1:] if size > 400_000 else \
            f.read().decode("utf-8", "replace").splitlines()
    out = []
    for ln in reversed(chunk):
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        if level and row.get("level") != level:
            continue
        row["msg"] = sanitize.text(row.get("msg"), 2000)
        if row.get("exc"):
            row["exc"] = sanitize.stack(row["exc"])
        out.append(row)
        if len(out) >= limit:
            break
    return out
