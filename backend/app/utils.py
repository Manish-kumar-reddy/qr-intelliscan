"""Shared helpers: clock, audit logging, settings store, public URLs."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from .config import get_settings
from .models import ActivityLog, AppSetting, User


# --------------------------------------------------------------------------- clock
def now_utc() -> datetime:
    """Server clock (naive UTC). Tests monkeypatch this function."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt_utc: datetime) -> datetime:
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(get_settings().tz)


def local_now() -> datetime:
    return to_local(now_utc())


def local_today() -> date:
    return local_now().date()


def parse_to_utc(value: str | datetime) -> datetime:
    """Parse ISO datetime. Naive values are interpreted in the office timezone."""
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=get_settings().tz)
    return dt.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)


def iso_ms(dt: datetime | None) -> str | None:
    """Millisecond-precision UTC timestamp, used to synchronise countdowns across devices."""
    if dt is None:
        return None
    return dt.isoformat(timespec="milliseconds") + "Z"


def iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(microsecond=0).isoformat() + "Z"


# --------------------------------------------------------------------------- audit
def audit(db: Session, actor: User | None, action: str, summary: str, *, entity_type: str | None = None,
          entity_id: Any = None, details: dict | None = None, request: Request | None = None) -> None:
    db.add(ActivityLog(
        actor_id=actor.id if actor else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        summary=summary[:300],
        details=details,
        ip_address=(request.client.host if request and request.client else None),
    ))


# --------------------------------------------------------------------------- settings store
DEFAULT_SETTINGS: dict[str, Any] = {
    "attendance_windows": [
        {"key": "morning", "label": "Morning", "start": "10:00", "end": "10:30"},
        {"key": "afternoon", "label": "Afternoon", "start": "14:00", "end": "14:30"},
        {"key": "evening", "label": "Evening", "start": "17:30", "end": "18:00"},
    ],
    "working_hours": {"start": "10:00", "end": "18:00"},
    "working_days": [0, 1, 2, 3, 4],  # Monday=0
    "geofence_policy": "reject",       # reject | flag
    "max_gps_accuracy_m": 150,
    # Intern attendance: "office" follows the employee windows/days above; "custom" uses its own schedule.
    "intern_attendance": {
        "mode": "office",
        "windows": [
            {"key": "morning", "label": "Morning", "start": "10:00", "end": "10:30"},
            {"key": "evening", "label": "Evening", "start": "17:30", "end": "18:00"},
        ],
        "working_days": [0, 1, 2, 3, 4],
        "day_end": "18:00",
        "trainers_can_manage": True,
    },
    # Users (beyond admins and trainers) an administrator allowed to verify meeting-room tickets at the door.
    "room_operators": [],
}


def get_setting(db: Session, key: str) -> Any:
    # Keys without a stored row fall back to DEFAULT_SETTINGS. The session's identity map cannot remember a *missing*
    # row, so without this per-session note every call ran a query (hundreds per dashboard request - slow when the
    # database is across the network). The note lives only as long as the request's session.
    # Stored rows need the same care: the identity map holds objects only weakly, so a row nobody kept a reference to
    # was garbage-collected and fetched again on the next call (the attendance trend asks for settings per employee
    # per day). Holding the row for the session's lifetime makes repeat reads free; a commit still expires and
    # reloads it as usual, because it is the same ORM object.
    missing = db.info.setdefault("qris_missing_settings", set())
    if key in missing:
        return DEFAULT_SETTINGS.get(key)
    rows = db.info.setdefault("qris_setting_rows", {})
    row = rows.get(key)
    if row is None or row not in db:
        row = db.get(AppSetting, key)
        if row is None:
            missing.add(key)
            return DEFAULT_SETTINGS.get(key)
        rows[key] = row
    return row.value


def set_setting(db: Session, key: str, value: Any) -> None:
    db.info.setdefault("qris_missing_settings", set()).discard(key)
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        row = AppSetting(key=key, value=value)
        db.add(row)
    db.info.setdefault("qris_setting_rows", {})[key] = row


# --------------------------------------------------------------------------- public URLs
def public_base_url(request: Request | None = None) -> str:
    """Base URL embedded in QR codes.

    Priority: PUBLIC_APP_URL env  ->  admin-configured value  ->  browser Origin header.
    """
    s = get_settings()
    if s.public_app_url:
        return s.public_app_url.rstrip("/")
    from .database import SessionLocal

    with SessionLocal() as db:
        configured = get_setting(db, "public_app_url")
    if configured:
        return str(configured).rstrip("/")
    origin = None
    if request is not None:
        origin = request.headers.get("x-app-origin") or request.headers.get("origin")
    origin = (origin or "http://localhost:5173").rstrip("/")
    if not s.is_production:
        origin = _lan_substitute(origin)
    return origin


def lan_ip() -> str | None:
    """Best-effort LAN IP of this machine (no packets are sent)."""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def _lan_substitute(origin: str) -> str:
    """In development, replace localhost in QR URLs with the LAN IP so phones on the same Wi-Fi can open them."""
    from urllib.parse import urlparse

    u = urlparse(origin)
    if u.hostname in ("localhost", "127.0.0.1", "::1"):
        ip = lan_ip()
        if ip:
            return f"{u.scheme}://{ip}{':' + str(u.port) if u.port else ''}"
    return origin


def qr_url(kind: str, token: str, request: Request | None = None) -> str:
    """kind: e (employee), s (intern), r (room), a (answer option), q (question)."""
    return f"{public_base_url(request)}/{kind}/{token}"


def extract_token(payload: str) -> str:
    """Accept raw tokens, new URLs (/e/<t>) and legacy URLs (?profile=<t>, ?room=<t>)."""
    value = (payload or "").strip()
    if not value:
        return ""
    if "?" in value:
        from urllib.parse import parse_qs, urlparse
        qs = parse_qs(urlparse(value).query)
        for k in ("profile", "room", "answer", "t"):
            if qs.get(k):
                return qs[k][0].strip()
    return value.split("#")[0].rstrip("/").split("/")[-1]


def qr_kind(payload: str) -> str | None:
    value = (payload or "").strip().split("?")[0].rstrip("/")
    parts = value.split("/")
    if len(parts) >= 2 and parts[-2] in ("e", "s", "r", "a", "q", "t"):
        return parts[-2]
    if "profile=" in payload:
        return "e"
    if "room=" in payload:
        return "r"
    return None


# --------------------------------------------------------------------------- Student -> Intern compatibility
_LEGACY_TERMS = {"student": "intern", "students": "interns"}


def legacy_term(v):
    """Accept the pre-rename values ('student', 'students') from old clients, links and scripts."""
    return _LEGACY_TERMS.get(v, v) if isinstance(v, str) else v
