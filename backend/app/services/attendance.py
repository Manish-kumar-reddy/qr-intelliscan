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


def windows(db: Session) -> list[dict]:
    return get_setting(db, "attendance_windows")


def current_window(db: Session, at_local: datetime) -> dict | None:
    t = at_local.time()
    for w in windows(db):
        if _t(w["start"]) <= t < _t(w["end"]):
            return w
    return None


def is_working_day(db: Session, d: date) -> bool:
    return d.weekday() in get_setting(db, "working_days")


def next_window(db: Session, at_local: datetime) -> dict | None:
    """Next window opening (today or a following working day)."""
    for offset in range(0, 8):
        d = at_local.date() + timedelta(days=offset)
        if not is_working_day(db, d):
            continue
        for w in windows(db):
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


def day_status(db: Session, d: date, valid_count: int) -> str:
    """full | partial | absent | pending | non_working"""
    total = len(windows(db))
    if valid_count >= total:
        return "full"
    now = local_now()
    end_of_day = _t(get_setting(db, "working_hours")["end"])
    day_over = d < now.date() or (d == now.date() and now.time() >= end_of_day)
    if valid_count > 0:
        return "partial" if day_over else "in_progress"
    if not is_working_day(db, d):
        return "non_working"
    if d > now.date():
        return "upcoming"
    return "absent" if day_over else "pending"


def record_out(r: AttendanceRecord) -> dict:
    local = to_local(r.scanned_at)
    return {
        "id": r.id, "employee_id": r.employee_id, "work_date": r.work_date.isoformat(), "window": r.window,
        "scanned_at": r.scanned_at.isoformat() + "Z", "local_time": local.strftime("%I:%M %p"),
        "latitude": r.latitude, "longitude": r.longitude, "accuracy_m": r.accuracy_m,
        "distance_m": round(r.distance_m, 1) if r.distance_m is not None else None,
        "location_status": r.location_status, "note": r.note,
    }
