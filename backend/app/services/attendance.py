"""Attendance window, geofence and daily status logic."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AttendanceRecord, OfficeLocation
from ..utils import get_setting, local_now, to_local


def _t(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def employee_schedule(db: Session) -> dict:
    return {"kind": "employee", "windows": get_setting(db, "attendance_windows"),
            "working_days": get_setting(db, "working_days"), "day_end": get_setting(db, "working_hours")["end"]}


def intern_settings(db: Session) -> dict:
    from ..utils import DEFAULT_SETTINGS
    return {**DEFAULT_SETTINGS["intern_attendance"], **(get_setting(db, "intern_attendance") or {})}


def intern_schedule(db: Session) -> dict:
    """The schedule interns are measured against: office timings, or the separately configured internship one."""
    cfg = intern_settings(db)
    if cfg.get("mode") == "custom":
        return {"kind": "intern", "mode": "custom", "windows": cfg["windows"], "working_days": cfg["working_days"],
                "day_end": cfg.get("day_end") or max(w["end"] for w in cfg["windows"])}
    return {**employee_schedule(db), "kind": "intern", "mode": "office"}


def windows(db: Session, sch: dict | None = None) -> list[dict]:
    return (sch or employee_schedule(db))["windows"]


def current_window(db: Session, at_local: datetime, sch: dict | None = None) -> dict | None:
    t = at_local.time()
    for w in windows(db, sch):
        if _t(w["start"]) <= t < _t(w["end"]):
            return w
    return None


def is_working_day(db: Session, d: date, sch: dict | None = None) -> bool:
    days = sch["working_days"] if sch else get_setting(db, "working_days")
    return d.weekday() in days


def next_window(db: Session, at_local: datetime, sch: dict | None = None) -> dict | None:
    """Next window opening (today or a following working day)."""
    for offset in range(0, 8):
        d = at_local.date() + timedelta(days=offset)
        if not is_working_day(db, d, sch):
            continue
        for w in windows(db, sch):
            start = datetime.combine(d, _t(w["start"]), tzinfo=at_local.tzinfo)
            end = datetime.combine(d, _t(w["end"]), tzinfo=at_local.tzinfo)
            if end > at_local:
                return {**w, "date": d.isoformat(), "opens_at": start.isoformat(), "closes_at": end.isoformat(),
                        "is_open": start <= at_local < end}
    return None


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def nearest_office(db: Session, lat: float, lon: float) -> tuple[OfficeLocation | None, float | None]:
    best, best_d = None, None
    for office in db.scalars(select(OfficeLocation).where(OfficeLocation.is_active.is_(True))):
        d = haversine_m(lat, lon, office.latitude, office.longitude)
        if best_d is None or d < best_d:
            best, best_d = office, d
    return best, best_d


def day_status(db: Session, d: date, valid_count: int, sch: dict | None = None) -> str:
    """full | partial | absent | pending | non_working"""
    total = len(windows(db, sch))
    if valid_count >= total:
        return "full"
    now = local_now()
    end_of_day = _t(sch["day_end"] if sch else get_setting(db, "working_hours")["end"])
    day_over = d < now.date() or (d == now.date() and now.time() >= end_of_day)
    if valid_count > 0:
        return "partial" if day_over else "in_progress"
    if not is_working_day(db, d, sch):
        return "non_working"
    if d > now.date():
        return "upcoming"
    return "absent" if day_over else "pending"


def record_out(r) -> dict:
    """An employee or intern attendance record as JSON."""
    local = to_local(r.scanned_at)
    owner = {"employee_id": r.employee_id} if hasattr(r, "employee_id") else {"intern_id": r.intern_id}
    return {
        "id": r.id, **owner, "work_date": r.work_date.isoformat(), "window": r.window,
        "scanned_at": r.scanned_at.isoformat() + "Z", "local_time": local.strftime("%I:%M %p"),
        "latitude": r.latitude, "longitude": r.longitude, "accuracy_m": r.accuracy_m,
        "distance_m": round(r.distance_m, 1) if r.distance_m is not None else None,
        "location_status": r.location_status, "note": r.note,
    }
