"""Intern attendance: QR check-ins with server time and GPS verification, on the office timings or a separately
configured internship schedule. Interns mark their own attendance; administrators (and trainers, when allowed in
the schedule settings) see daily attendance, monthly percentages, history, missed checkpoints and reports.

Records live in their own table (intern_attendance_records) so employee attendance and its reports are untouched.
"""
from __future__ import annotations

import calendar
import csv
import io
import math
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import InternAttendanceRecord, InternProfile, User
from ..security import get_current_user, require_admin
from ..services import attendance as svc
from ..utils import audit, extract_token, get_setting, local_now, now_utc, set_setting
from .attendance import GPS_DISCLAIMER, ScanIn, _range, _reject

router = APIRouter(prefix="/api/intern-attendance", tags=["Intern attendance"])
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
Rec = InternAttendanceRecord


# --------------------------------------------------------------------------- access
def _my_intern(user: User, db: Session) -> InternProfile:
    if user.role != "intern":
        raise HTTPException(403, "Intern attendance is only available to intern accounts.")
    p = db.scalar(select(InternProfile).where(InternProfile.user_id == user.id))
    if p is None:
        raise HTTPException(404, {"reason": "not_linked", "message": "Your intern account has no intern record yet. "
                                  "An administrator can create it on the Interns page."})
    if not user.is_active:
        raise HTTPException(403, "Your account is inactive.")
    return p


def require_manager(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    """Administrators always; trainers when the intern schedule allows them to manage intern attendance."""
    if user.role == "admin":
        return user
    if user.role == "trainer" and svc.intern_settings(db).get("trainers_can_manage"):
        return user
    raise HTTPException(403, "Only administrators and authorised trainers can view intern attendance.")


def _in_term(p: InternProfile, d: date) -> bool:
    """False before the date of joining and after the internship end date (those days are never counted)."""
    return not (p.joined_on and d < p.joined_on) and not (p.end_on and d > p.end_on)


def _active_interns(db: Session) -> list[InternProfile]:
    return list(db.scalars(select(InternProfile).join(User, User.id == InternProfile.user_id)
                           .where(User.is_active.is_(True)).order_by(InternProfile.full_name)))


def _person(p: InternProfile) -> dict:
    return {"intern_id": p.id, "intern_code": p.intern_code, "full_name": p.full_name,
            "department": p.department, "designation": p.designation, "institution": p.institution,
            "joined_on": p.joined_on.isoformat() if p.joined_on else None,
            "end_on": p.end_on.isoformat() if p.end_on else None}


def _percentage(sch: dict, statuses: list[tuple[date, str, int]]) -> dict:
    required = len(sch["windows"])
    worked = [(d, s, c) for d, s, c in statuses if s in ("full", "partial", "absent")]
    expected = len(worked) * required
    got = sum(c for _, _, c in worked)
    return {
        "full": sum(1 for _, s, _ in worked if s == "full"),
        "partial": sum(1 for _, s, _ in worked if s == "partial"),
        "absent": sum(1 for _, s, _ in worked if s == "absent"),
        "working_days": len(worked), "checkpoints": got, "expected_checkpoints": expected,
        "missed_checkpoints": expected - got,
        "percentage": round(100 * got / expected, 1) if expected else None,
    }


def _today_payload(db: Session, p: InternProfile, sch: dict) -> dict:
    now = local_now()
    today = now.date()
    recs = {r.window: r for r in db.scalars(select(Rec).where(Rec.intern_id == p.id, Rec.work_date == today))}
    working = svc.is_working_day(db, today, sch) and _in_term(p, today)
    checkpoints = []
    for w in sch["windows"]:
        start, end = svc._t(w["start"]), svc._t(w["end"])
        r = recs.get(w["key"])
        if r:
            state = "flagged" if r.location_status == "flagged" else "completed"
        elif not working:
            state = "non_working"
        elif start <= now.time() < end:
            state = "open"
        elif now.time() >= end:
            state = "missed"
        else:
            state = "upcoming"
        checkpoints.append({**w, "state": state, "record": svc.record_out(r) if r else None})
    return {
        "date": today.isoformat(), "server_time": now.isoformat(), "is_working_day": working,
        "status": svc.day_status(db, today, len(recs), sch) if _in_term(p, today) else "outside_internship",
        "completed": len(recs), "required": len(checkpoints), "checkpoints": checkpoints,
        "current_window": svc.current_window(db, now, sch), "next_window": svc.next_window(db, now, sch),
        "schedule": {"mode": sch["mode"], "working_days": sch["working_days"], "day_end": sch["day_end"]},
        "disclaimer": GPS_DISCLAIMER,
    }


# --------------------------------------------------------------------------- intern
@router.post("/scan", summary="Record intern attendance by scanning your own intern ID QR")
def scan(body: ScanIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _my_intern(user, db)
    sch = svc.intern_schedule(db)
    token = extract_token(body.qr_payload)
    if token != p.qr_token:
        owner = db.scalar(select(InternProfile).where(InternProfile.qr_token == token))
        if owner:
            audit(db, user, "intern_attendance.foreign_qr", f"{user.full_name} attempted to scan {owner.full_name}'s "
                  "intern ID QR", entity_type="intern", entity_id=owner.id, request=request)
            db.commit()
            _reject(403, "not_your_qr", "This QR code belongs to another intern. Scan your own intern ID card.")
        _reject(400, "invalid_qr", "This is not a valid intern ID QR code. Scan the QR on your own intern ID card.")

    now = local_now()                     # server time - device time is never trusted
    if p.joined_on and now.date() < p.joined_on:
        _reject(400, "not_started", f"Your internship starts on {p.joined_on.strftime('%d/%m/%Y')}.")
    if p.end_on and now.date() > p.end_on:
        _reject(400, "internship_ended", f"Your internship ended on {p.end_on.strftime('%d/%m/%Y')}.")
    if not svc.is_working_day(db, now.date(), sch):
        _reject(400, "non_working_day", "Today is not an internship working day.")
    window = svc.current_window(db, now, sch)
    if not window:
        _reject(400, "outside_window",
                f"Attendance is not open right now (server time {now.strftime('%I:%M %p')} IST).",
                next_window=svc.next_window(db, now, sch))
    if db.scalar(select(Rec.id).where(Rec.intern_id == p.id, Rec.work_date == now.date(), Rec.window == window["key"])):
        _reject(409, "duplicate", f"You have already checked in for the {window['label'].lower()} window.")

    if body.latitude is None or body.longitude is None:
        msg = {
            "permission_denied": "Location permission was denied. Allow location access in your browser settings and try again.",
            "unsupported": "This browser does not support location services. Use Chrome or Safari over HTTPS.",
            "timeout": "Could not get your location in time. Move near a window or enable precise location.",
        }.get(body.location_error or "", "Location is required to verify you are at the office.")
        _reject(422, "location_required", msg)
    if not all(map(math.isfinite, [body.latitude, body.longitude])):
        _reject(422, "invalid_location", "Invalid coordinates received.")
    max_acc = float(get_setting(db, "max_gps_accuracy_m"))
    if body.accuracy is not None and body.accuracy > max_acc:
        _reject(422, "low_accuracy", f"GPS accuracy is too low (±{body.accuracy:.0f} m; maximum ±{max_acc:.0f} m). "
                "Enable precise location and try again.")
    office, distance = svc.nearest_office(db, body.latitude, body.longitude)
    if not office:
        _reject(503, "no_office", "No office location is configured. Ask an administrator to set it in Settings.")
    inside = distance <= office.radius_m
    status = "verified"
    if not inside:
        if get_setting(db, "geofence_policy") == "reject":
            audit(db, user, "intern_attendance.rejected_geofence",
                  f"{p.full_name} scanned {distance:.0f} m from {office.name}", entity_type="intern",
                  entity_id=p.id, request=request)
            db.commit()
            _reject(403, "outside_geofence", f"You are {distance:.0f} m from {office.name}. Attendance must be marked "
                    f"within {office.radius_m:.0f} m of the office.", distance_m=round(distance))
        status = "flagged"
    rec = Rec(intern_id=p.id, work_date=now.date(), window=window["key"], scanned_at=now_utc(),
              latitude=body.latitude, longitude=body.longitude, accuracy_m=body.accuracy, distance_m=distance,
              office_id=office.id, location_status=status,
              note=None if inside else f"Outside geofence by {distance - office.radius_m:.0f} m")
    db.add(rec)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        _reject(409, "duplicate", f"You have already checked in for the {window['label'].lower()} window.")
    audit(db, user, "intern_attendance.recorded", f"{p.full_name} checked in ({window['label']}, {status})",
          entity_type="intern_attendance", entity_id=rec.id, request=request)
    db.commit()
    return {"ok": True, "window": window, "location_status": status, "record": svc.record_out(rec),
            "office": office.name, "today": _today_payload(db, p, sch)}


@router.get("/me/today", summary="Today's checkpoints for the signed-in intern")
def my_today(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _today_payload(db, _my_intern(user, db), svc.intern_schedule(db))


def _month(db: Session, p: InternProfile, sch: dict, y: int, m: int) -> dict:
    first, last = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    counts: dict[date, int] = defaultdict(int)
    for r in db.scalars(select(Rec).where(Rec.intern_id == p.id, Rec.work_date.between(first, last))):
        counts[r.work_date] += 1
    days, stats = [], []
    d = first
    while d <= last:
        c = counts.get(d, 0)
        if not _in_term(p, d) and c == 0:
            st = "not_joined" if p.joined_on and d < p.joined_on else "ended"
        else:
            st = svc.day_status(db, d, c, sch)
            stats.append((d, st, c))
        days.append({"date": d.isoformat(), "status": st, "checkpoints": c})
        d += timedelta(days=1)
    return {"month": f"{y:04d}-{m:02d}", "days": days, "summary": _percentage(sch, stats)}


@router.get("/me/month", summary="Monthly attendance calendar and percentage for the signed-in intern")
def my_month(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    p = _my_intern(user, db)
    today = local_now().date()
    y, m = (int(x) for x in month.split("-")) if month else (today.year, today.month)
    return _month(db, p, svc.intern_schedule(db), y, m)


@router.get("/me/history", summary="Personal intern attendance scan history")
def my_history(limit: int = Query(60, le=500), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _my_intern(user, db)
    recs = db.scalars(select(Rec).where(Rec.intern_id == p.id).order_by(Rec.scanned_at.desc()).limit(limit))
    return [svc.record_out(r) for r in recs]


# --------------------------------------------------------------------------- admins and authorised trainers
@router.get("/summary", summary="Daily intern attendance (admin / authorised trainer)")
def daily_summary(day: date | None = None, _: User = Depends(require_manager), db: Session = Depends(get_db)):
    sch = svc.intern_schedule(db)
    day = day or local_now().date()
    recs = defaultdict(dict)
    for r in db.scalars(select(Rec).where(Rec.work_date == day)):
        recs[r.intern_id][r.window] = svc.record_out(r)
    rows, totals = [], defaultdict(int)
    for p in _active_interns(db):
        mine = recs.get(p.id, {})
        if not _in_term(p, day) and not mine:
            continue
        st = svc.day_status(db, day, len(mine), sch)
        totals[st] += 1
        totals["flagged"] += sum(1 for r in mine.values() if r["location_status"] == "flagged")
        missed = [w["label"] for w in sch["windows"] if w["key"] not in mine and _window_over(day, w)]
        rows.append({**_person(p), "status": st, "checkpoints": mine, "count": len(mine), "missed": missed})
    present = totals["full"] + totals["partial"] + totals["in_progress"]
    return {
        "date": day.isoformat(), "windows": sch["windows"], "schedule_mode": sch["mode"], "total_interns": len(rows),
        "full": totals["full"], "partial": totals["partial"] + totals["in_progress"], "absent": totals["absent"],
        "pending": totals["pending"], "flagged": totals["flagged"], "present": present,
        "attendance_rate": round(100 * present / len(rows), 1) if rows else None,
        "is_working_day": svc.is_working_day(db, day, sch), "rows": rows,
    }


def _window_over(day: date, w: dict) -> bool:
    now = local_now()
    return day < now.date() or (day == now.date() and now.time() >= svc._t(w["end"]))


@router.get("/report", summary="Intern-wise attendance percentage for a date range (admin / authorised trainer)")
def report(start: date | None = None, end: date | None = None, department: str | None = None,
           _: User = Depends(require_manager), db: Session = Depends(get_db)):
    sch = svc.intern_schedule(db)
    start, end = _range(start, end)
    interns = [p for p in _active_interns(db) if not department or p.department == department]
    counts: dict[tuple[int, date], int] = defaultdict(int)
    flagged: dict[int, int] = defaultdict(int)
    for r in db.scalars(select(Rec).where(Rec.work_date.between(start, end))):
        counts[(r.intern_id, r.work_date)] += 1
        flagged[r.intern_id] += r.location_status == "flagged"
    rows = []
    for p in interns:
        stats = []
        d = start
        while d <= end:
            if _in_term(p, d):
                c = counts.get((p.id, d), 0)
                stats.append((d, svc.day_status(db, d, c, sch), c))
            d += timedelta(days=1)
        rows.append({**_person(p), "flagged": flagged[p.id], **_percentage(sch, stats)})
    return {"start": start.isoformat(), "end": end.isoformat(), "rows": rows}


@router.get("/interns/{iid}/month", summary="One intern's monthly calendar (admin / authorised trainer)")
def intern_month(iid: int, month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
                 _: User = Depends(require_manager), db: Session = Depends(get_db)):
    p = db.get(InternProfile, iid)
    if p is None:
        raise HTTPException(404, "Intern not found.")
    today = local_now().date()
    y, m = (int(x) for x in month.split("-")) if month else (today.year, today.month)
    return {**_person(p), **_month(db, p, svc.intern_schedule(db), y, m)}


@router.get("/records", summary="Raw intern scan records for a date range (admin / authorised trainer)")
def records(start: date | None = None, end: date | None = None, intern_id: int | None = None,
            _: User = Depends(require_manager), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    stmt = (select(Rec).options(selectinload(Rec.intern)).where(Rec.work_date.between(start, end))
            .order_by(Rec.scanned_at.desc()).limit(5000))
    if intern_id:
        stmt = stmt.where(Rec.intern_id == intern_id)
    return [{**svc.record_out(r), "intern_code": r.intern.intern_code, "full_name": r.intern.full_name,
             "department": r.intern.department} for r in db.scalars(stmt)]


@router.get("/export.csv", summary="CSV report of intern attendance (admin / authorised trainer)")
def export_csv(start: date | None = None, end: date | None = None, request: Request = None,
               user: User = Depends(require_manager), db: Session = Depends(get_db)):
    sch = svc.intern_schedule(db)
    start, end = _range(start, end)
    wins = sch["windows"]
    recs = defaultdict(dict)
    for r in db.scalars(select(Rec).where(Rec.work_date.between(start, end))):
        recs[(r.intern_id, r.work_date)][r.window] = r
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Intern ID", "Name", "Department", "Status", *[f"{x['label']} (IST)" for x in wins],
                *[f"{x['label']} location" for x in wins], "Missed checkpoints"])
    interns = _active_interns(db)
    d = start
    while d <= end:
        for p in interns:
            if not _in_term(p, d):
                continue
            mine = recs.get((p.id, d), {})
            st = svc.day_status(db, d, len(mine), sch)
            if st in ("non_working", "upcoming"):
                continue
            times = [svc.record_out(mine[x["key"]])["local_time"] if x["key"] in mine else "" for x in wins]
            locs = [mine[x["key"]].location_status if x["key"] in mine else "" for x in wins]
            missed = "; ".join(x["label"] for x in wins if x["key"] not in mine and _window_over(d, x))
            w.writerow([d.isoformat(), p.intern_code, p.full_name, p.department or "", st, *times, *locs, missed])
        d += timedelta(days=1)
    audit(db, user, "intern_attendance.exported", f"Exported intern attendance CSV {start} – {end}", request=request)
    db.commit()
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="intern_attendance_{start}_{end}.csv"'})


# --------------------------------------------------------------------------- schedule settings
class WindowIn(BaseModel):
    key: str = Field(..., pattern=r"^[a-z_]{2,20}$")
    label: str = Field(..., min_length=2, max_length=30)
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _time(cls, v):
        if not TIME_RE.match(v):
            raise ValueError("Use HH:MM 24-hour format.")
        return v


class ScheduleIn(BaseModel):
    mode: Literal["office", "custom"]
    windows: list[WindowIn] | None = Field(None, min_length=1, max_length=6)
    working_days: list[int] | None = None
    day_end: str | None = None
    trainers_can_manage: bool | None = None


@router.get("/schedule", summary="Intern attendance schedule (admin / authorised trainer)")
def get_schedule(_: User = Depends(require_manager), db: Session = Depends(get_db)):
    return {"settings": svc.intern_settings(db), "effective": svc.intern_schedule(db),
            "office": svc.employee_schedule(db)}


@router.put("/schedule", summary="Update the intern attendance schedule (admin)")
def put_schedule(body: ScheduleIn, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    cfg = svc.intern_settings(db)
    data = body.model_dump(exclude_none=True)
    if "windows" in data:
        wins = sorted(data["windows"], key=lambda x: x["start"])
        for x in wins:
            if x["end"] <= x["start"]:
                raise HTTPException(422, f"Window '{x['label']}' must end after it starts.")
        for a, b in zip(wins, wins[1:]):
            if b["start"] < a["end"]:
                raise HTTPException(422, f"Windows '{a['label']}' and '{b['label']}' overlap.")
        if len({x["key"] for x in wins}) != len(wins):
            raise HTTPException(422, "Window keys must be unique.")
        data["windows"] = wins
    if "working_days" in data:
        if not data["working_days"] or not all(0 <= x <= 6 for x in data["working_days"]):
            raise HTTPException(422, "Choose at least one working day (0 = Monday … 6 = Sunday).")
        data["working_days"] = sorted(set(data["working_days"]))
    if "day_end" in data and not TIME_RE.match(data["day_end"]):
        raise HTTPException(422, "Day end must be HH:MM (24-hour).")
    cfg.update(data)
    if cfg["mode"] == "custom" and cfg.get("day_end") and cfg["day_end"] < max(x["end"] for x in cfg["windows"]):
        raise HTTPException(422, "The internship day must end after the last check-in window closes.")
    set_setting(db, "intern_attendance", cfg)
    audit(db, admin, "intern_attendance.schedule", f"Intern attendance schedule: {cfg['mode']}",
          entity_type="settings", details=cfg, request=request)
    db.commit()
    return get_schedule(admin, db)
