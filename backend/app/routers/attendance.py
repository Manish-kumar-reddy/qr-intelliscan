from __future__ import annotations

import calendar
import csv
import io
import math
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import AttendanceRecord, Employee, OfficeLocation, User
from ..security import get_current_user, require_admin
from ..services import attendance as svc
from ..utils import audit, extract_token, get_setting, local_now, now_utc

router = APIRouter(prefix="/api/attendance", tags=["Attendance"])

GPS_DISCLAIMER = ("GPS verification confirms the device location at scan time only. It cannot guarantee "
                  "continuous presence and cannot prevent every form of location spoofing.")


class ScanIn(BaseModel):
    qr_payload: str = Field(..., min_length=4, max_length=500)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    accuracy: float | None = Field(None, ge=0, le=100000)
    location_error: str | None = Field(None, max_length=60)  # permission_denied | unavailable | timeout | unsupported


class OfficeIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    radius_m: float = Field(150, ge=20, le=5000)
    is_active: bool = True


def _reject(code: int, reason: str, message: str, **extra):
    raise HTTPException(code, {"reason": reason, "message": message, **extra})


def _my_employee(user: User) -> Employee:
    if user.role not in ("employee", "admin") or not user.employee:
        raise HTTPException(403, "Attendance is only available to accounts linked to an employee record.")
    if not user.employee.is_active:
        raise HTTPException(403, "Your employee record is inactive.")
    return user.employee


def _today_payload(db: Session, emp: Employee) -> dict:
    now = local_now()
    today = now.date()
    recs = {r.window: r for r in db.scalars(select(AttendanceRecord).where(
        AttendanceRecord.employee_id == emp.id, AttendanceRecord.work_date == today))}
    checkpoints = []
    for w in svc.windows(db):
        start, end = svc._t(w["start"]), svc._t(w["end"])
        r = recs.get(w["key"])
        if r:
            state = "flagged" if r.location_status == "flagged" else "completed"
        elif not svc.is_working_day(db, today):
            state = "non_working"
        elif start <= now.time() < end:
            state = "open"
        elif now.time() >= end:
            state = "missed"
        else:
            state = "upcoming"
        checkpoints.append({**w, "state": state, "record": svc.record_out(r) if r else None})
    return {
        "date": today.isoformat(), "server_time": now.isoformat(),
        "is_working_day": svc.is_working_day(db, today),
        "status": svc.day_status(db, today, len(recs)),
        "completed": len(recs), "required": len(checkpoints),
        "checkpoints": checkpoints, "current_window": svc.current_window(db, now),
        "next_window": svc.next_window(db, now), "disclaimer": GPS_DISCLAIMER,
    }


# --------------------------------------------------------------------------- employee
@router.post("/scan", summary="Record attendance by scanning your own employee ID QR")
def scan(body: ScanIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    emp = _my_employee(user)
    token = extract_token(body.qr_payload)
    if token != emp.qr_token:
        owner = db.scalar(select(Employee).where(Employee.qr_token == token))
        if owner:
            audit(db, user, "attendance.foreign_qr", f"{user.full_name} attempted to scan {owner.full_name}'s ID QR",
                  entity_type="employee", entity_id=owner.id, request=request)
            db.commit()
            _reject(403, "not_your_qr", "This QR code belongs to another employee. Scan your own ID card.")
        _reject(400, "invalid_qr", "This is not a valid employee ID QR code.")

    now = local_now()  # server time - device time is never trusted
    if not svc.is_working_day(db, now.date()):
        _reject(400, "non_working_day", "Today is not a configured working day.")
    window = svc.current_window(db, now)
    if not window:
        nxt = svc.next_window(db, now)
        _reject(400, "outside_window",
                f"Attendance is not open right now (server time {now.strftime('%I:%M %p')} IST).",
                next_window=nxt)

    exists = db.scalar(select(AttendanceRecord.id).where(
        AttendanceRecord.employee_id == emp.id, AttendanceRecord.work_date == now.date(),
        AttendanceRecord.window == window["key"]))
    if exists:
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
            audit(db, user, "attendance.rejected_geofence",
                  f"{emp.full_name} scanned {distance:.0f} m from {office.name}", entity_type="employee",
                  entity_id=emp.id, request=request)
            db.commit()
            _reject(403, "outside_geofence",
                    f"You are {distance:.0f} m from {office.name}. Attendance must be marked within "
                    f"{office.radius_m:.0f} m of the office.", distance_m=round(distance))
        status = "flagged"

    rec = AttendanceRecord(employee_id=emp.id, work_date=now.date(), window=window["key"], scanned_at=now_utc(),
                           latitude=body.latitude, longitude=body.longitude, accuracy_m=body.accuracy,
                           distance_m=distance, office_id=office.id, location_status=status,
                           note=None if inside else f"Outside geofence by {distance - office.radius_m:.0f} m")
    db.add(rec)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        _reject(409, "duplicate", f"You have already checked in for the {window['label'].lower()} window.")
    audit(db, user, "attendance.recorded", f"{emp.full_name} checked in ({window['label']}, {status})",
          entity_type="attendance", entity_id=rec.id, request=request)
    db.commit()
    return {"ok": True, "window": window, "location_status": status, "record": svc.record_out(rec),
            "office": office.name, "today": _today_payload(db, emp)}


@router.get("/me/today", summary="Today's checkpoints for the signed-in employee")
def my_today(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _today_payload(db, _my_employee(user))


def _month_days(db: Session, emp_ids: list[int], year: int, month: int) -> dict:
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    counts: dict[tuple[int, date], int] = defaultdict(int)
    for r in db.scalars(select(AttendanceRecord).where(AttendanceRecord.employee_id.in_(emp_ids),
                                                       AttendanceRecord.work_date.between(first, last))):
        counts[(r.employee_id, r.work_date)] += 1
    return {"first": first, "last": last, "counts": counts}


def _percentage(db: Session, statuses: list[tuple[date, str, int]]) -> dict:
    required = len(svc.windows(db))
    worked = [(d, s, c) for d, s, c in statuses if s in ("full", "partial", "absent")]
    expected = len(worked) * required
    got = sum(c for _, _, c in worked)
    return {
        "full": sum(1 for _, s, _ in worked if s == "full"),
        "partial": sum(1 for _, s, _ in worked if s == "partial"),
        "absent": sum(1 for _, s, _ in worked if s == "absent"),
        "working_days": len(worked),
        "checkpoints": got, "expected_checkpoints": expected,
        "percentage": round(100 * got / expected, 1) if expected else None,
    }


@router.get("/me/month", summary="Monthly attendance calendar for the signed-in employee")
def my_month(month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    emp = _my_employee(user)
    today = local_now().date()
    y, m = (int(x) for x in month.split("-")) if month else (today.year, today.month)
    info = _month_days(db, [emp.id], y, m)
    days, stats = [], []
    d = info["first"]
    while d <= info["last"]:
        c = info["counts"].get((emp.id, d), 0)
        st = svc.day_status(db, d, c)
        if emp.joined_on and d < emp.joined_on and c == 0:
            st = "not_joined"
        days.append({"date": d.isoformat(), "status": st, "checkpoints": c})
        stats.append((d, st, c))
        d += timedelta(days=1)
    return {"month": f"{y:04d}-{m:02d}", "days": days, "summary": _percentage(db, stats)}


@router.get("/me/history", summary="Personal attendance scan history")
def my_history(limit: int = Query(60, le=500), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    emp = _my_employee(user)
    recs = db.scalars(select(AttendanceRecord).where(AttendanceRecord.employee_id == emp.id)
                      .order_by(AttendanceRecord.scanned_at.desc()).limit(limit))
    return [svc.record_out(r) for r in recs]


# --------------------------------------------------------------------------- admin
def _active_employees(db: Session) -> list[Employee]:
    return list(db.scalars(select(Employee).where(Employee.is_active.is_(True)).order_by(Employee.full_name)))


@router.get("/summary", summary="Daily attendance overview (admin)")
def daily_summary(day: date | None = None, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    day = day or local_now().date()
    emps = _active_employees(db)
    recs = defaultdict(dict)
    for r in db.scalars(select(AttendanceRecord).where(AttendanceRecord.work_date == day)):
        recs[r.employee_id][r.window] = svc.record_out(r)
    rows, totals = [], defaultdict(int)
    for e in emps:
        mine = recs.get(e.id, {})
        st = svc.day_status(db, day, len(mine))
        if e.joined_on and day < e.joined_on and not mine:
            continue
        totals[st] += 1
        totals["flagged"] += sum(1 for r in mine.values() if r["location_status"] == "flagged")
        rows.append({"employee_id": e.id, "employee_code": e.employee_code, "full_name": e.full_name,
                     "department": e.department, "status": st, "checkpoints": mine, "count": len(mine)})
    present = totals["full"] + totals["partial"] + totals["in_progress"]
    return {
        "date": day.isoformat(), "windows": svc.windows(db), "total_employees": len(rows),
        "full": totals["full"], "partial": totals["partial"] + totals["in_progress"],
        "absent": totals["absent"], "pending": totals["pending"], "flagged": totals["flagged"],
        "present": present, "attendance_rate": round(100 * present / len(rows), 1) if rows else None,
        "is_working_day": svc.is_working_day(db, day), "rows": rows,
    }


@router.get("/trend", summary="Daily attendance trend (admin)")
def trend(days: int = Query(14, ge=1, le=120), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    end = local_now().date()
    start = end - timedelta(days=days - 1)
    emps = _active_employees(db)
    counts: dict[tuple[int, date], int] = defaultdict(int)
    for r in db.scalars(select(AttendanceRecord).where(AttendanceRecord.work_date.between(start, end))):
        counts[(r.employee_id, r.work_date)] += 1
    out = []
    d = start
    while d <= end:
        if svc.is_working_day(db, d):
            agg = defaultdict(int)
            for e in emps:
                if e.joined_on and d < e.joined_on:
                    continue
                agg[svc.day_status(db, d, counts.get((e.id, d), 0))] += 1
            total = sum(agg.values())
            present = agg["full"] + agg["partial"] + agg["in_progress"]
            out.append({"date": d.isoformat(), "full": agg["full"], "partial": agg["partial"] + agg["in_progress"],
                        "absent": agg["absent"], "pending": agg["pending"], "total": total,
                        "rate": round(100 * present / total, 1) if total else 0})
        d += timedelta(days=1)
    return out


def _range(start: date | None, end: date | None) -> tuple[date, date]:
    today = local_now().date()
    end = end or today
    start = start or end.replace(day=1)
    if start > end:
        raise HTTPException(422, "Start date must be before end date.")
    if (end - start).days > 366:
        raise HTTPException(422, "Date range cannot exceed one year.")
    return start, end


@router.get("/report", summary="Employee-wise attendance report for a date range (admin)")
def report(start: date | None = None, end: date | None = None, department: str | None = None,
           _: User = Depends(require_admin), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    emps = [e for e in _active_employees(db) if not department or e.department == department]
    counts: dict[tuple[int, date], int] = defaultdict(int)
    flagged: dict[int, int] = defaultdict(int)
    for r in db.scalars(select(AttendanceRecord).where(AttendanceRecord.work_date.between(start, end))):
        counts[(r.employee_id, r.work_date)] += 1
        if r.location_status == "flagged":
            flagged[r.employee_id] += 1
    rows = []
    for e in emps:
        stats = []
        d = start
        while d <= end:
            if not (e.joined_on and d < e.joined_on):
                c = counts.get((e.id, d), 0)
                stats.append((d, svc.day_status(db, d, c), c))
            d += timedelta(days=1)
        rows.append({"employee_id": e.id, "employee_code": e.employee_code, "full_name": e.full_name,
                     "department": e.department, "flagged": flagged[e.id], **_percentage(db, stats)})
    return {"start": start.isoformat(), "end": end.isoformat(), "rows": rows}


@router.get("/records", summary="Raw scan records for a date range (admin)")
def records(start: date | None = None, end: date | None = None, employee_id: int | None = None,
            _: User = Depends(require_admin), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    stmt = (select(AttendanceRecord).options(selectinload(AttendanceRecord.employee))
            .where(AttendanceRecord.work_date.between(start, end))
            .order_by(AttendanceRecord.scanned_at.desc()).limit(5000))
    if employee_id:
        stmt = stmt.where(AttendanceRecord.employee_id == employee_id)
    return [{**svc.record_out(r), "employee_code": r.employee.employee_code, "full_name": r.employee.full_name,
             "department": r.employee.department} for r in db.scalars(stmt)]


@router.get("/export.csv", summary="CSV export of attendance (admin)")
def export_csv(start: date | None = None, end: date | None = None, request: Request = None,
               admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    start, end = _range(start, end)
    wins = svc.windows(db)
    emps = _active_employees(db)
    recs = defaultdict(dict)
    for r in db.scalars(select(AttendanceRecord).where(AttendanceRecord.work_date.between(start, end))):
        recs[(r.employee_id, r.work_date)][r.window] = r
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Employee ID", "Name", "Department", "Status",
                *[f"{x['label']} (IST)" for x in wins], *[f"{x['label']} location" for x in wins]])
    d = start
    while d <= end:
        for e in emps:
            if e.joined_on and d < e.joined_on:
                continue
            mine = recs.get((e.id, d), {})
            st = svc.day_status(db, d, len(mine))
            if st in ("non_working", "upcoming"):
                continue
            times = [svc.record_out(mine[x["key"]])["local_time"] if x["key"] in mine else "" for x in wins]
            locs = [mine[x["key"]].location_status if x["key"] in mine else "" for x in wins]
            w.writerow([d.isoformat(), e.employee_code, e.full_name, e.department, st, *times, *locs])
        d += timedelta(days=1)
    audit(db, admin, "attendance.exported", f"Exported attendance CSV {start} – {end}", request=request)
    db.commit()
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="attendance_{start}_{end}.csv"'})


# --------------------------------------------------------------------------- offices
def office_out(o: OfficeLocation) -> dict:
    return {"id": o.id, "name": o.name, "latitude": o.latitude, "longitude": o.longitude, "radius_m": o.radius_m,
            "is_active": o.is_active}


@router.get("/offices", summary="Office geofences")
def list_offices(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [office_out(o) for o in db.scalars(select(OfficeLocation).order_by(OfficeLocation.id))]


@router.post("/offices", status_code=201, summary="Add office geofence (admin)")
def add_office(body: OfficeIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    o = OfficeLocation(**body.model_dump())
    db.add(o)
    db.flush()
    audit(db, admin, "office.created", f"Added office geofence {o.name} ({o.radius_m:.0f} m)", entity_type="office",
          entity_id=o.id, request=request)
    db.commit()
    return office_out(o)


@router.put("/offices/{oid}", summary="Update office geofence (admin)")
def update_office(oid: int, body: OfficeIn, request: Request, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    o = db.get(OfficeLocation, oid)
    if not o:
        raise HTTPException(404, "Office not found.")
    for k, v in body.model_dump().items():
        setattr(o, k, v)
    audit(db, admin, "office.updated", f"Updated office geofence {o.name}", entity_type="office", entity_id=o.id,
          details=body.model_dump(), request=request)
    db.commit()
    return office_out(o)


@router.delete("/offices/{oid}", summary="Delete office geofence (admin)")
def delete_office(oid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    o = db.get(OfficeLocation, oid)
    if not o:
        raise HTTPException(404, "Office not found.")
    db.delete(o)
    audit(db, admin, "office.deleted", f"Deleted office geofence {o.name}", entity_type="office", entity_id=oid,
          request=request)
    db.commit()
    return {"ok": True}
