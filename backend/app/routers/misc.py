"""Dashboard, AI assistant, settings, activity log and QR tools."""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..database import get_db
from ..models import (
    ActivityLog, AnswerOption, Assessment, Employee, MeetingRoom, Question, RoomBooking, InternProfile, Submission,
    User,
)
from ..security import get_current_user, require_admin, require_staff_trainer
from ..services import question_codes
from ..services.ai import AIError, ai_status, generate_structured
from ..services.company import company_dict
from ..services.qr import make_png
from ..services.rooms import booking_out, room_states
from ..utils import (
    audit, extract_token, get_setting, iso_utc, now_utc, public_base_url, qr_kind, set_setting,
)
from . import attendance as attendance_router
from . import company as company_router
from . import rooms as rooms_router
from .assessments import state_of

router = APIRouter(tags=["Dashboard, AI & Settings"])


# --------------------------------------------------------------------------- activity
def activity_out(a: ActivityLog) -> dict:
    return {"id": a.id, "action": a.action, "summary": a.summary, "entity_type": a.entity_type,
            "entity_id": a.entity_id, "actor": a.actor.full_name if a.actor else "System",
            "actor_role": a.actor.role if a.actor else None, "ip_address": a.ip_address,
            "details": a.details, "created_at": iso_utc(a.created_at)}


@router.get("/api/activity", summary="Audit / activity log (admin)")
def activity(limit: int = Query(50, le=1000), action: str | None = None, q: str | None = None,
             _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(ActivityLog).order_by(ActivityLog.id.desc()).limit(limit)
    if action:
        stmt = stmt.where(ActivityLog.action.like(f"{action}%"))
    if q:
        stmt = stmt.where(ActivityLog.summary.ilike(f"%{q}%"))
    return [activity_out(a) for a in db.scalars(stmt)]


# --------------------------------------------------------------------------- dashboards
def _in_parallel(**jobs):
    """Run independent read-only sections at the same time, each with its own database session. With the database
    across the network, this turns the sum of the round trips into roughly the longest single section."""
    from concurrent.futures import ThreadPoolExecutor

    from ..database import SessionLocal

    import time

    timing: dict[str, tuple[float, float]] = {}

    def run(name, fn):
        t, c = time.perf_counter(), time.thread_time()
        with SessionLocal() as s:
            out = fn(s)
        timing[name] = ((time.perf_counter() - t) * 1000, (time.thread_time() - c) * 1000)
        return out
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as ex:
        futures = {k: ex.submit(run, k, fn) for k, fn in jobs.items()}
        out = {k: f.result() for k, f in futures.items()}
    # Server-Timing (wall and CPU milliseconds per section) - shows in the browser's network panel; no data in it.
    out["_timing"] = ", ".join(f"{k};dur={w:.0f}, {k}-cpu;dur={c:.0f}" for k, (w, c) in timing.items())
    return out


@router.get("/api/dashboard/admin", summary="Executive dashboard metrics (admin)")
def admin_dashboard(response: Response, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    def assessments_part(s):
        assessments = list(s.scalars(select(Assessment).where(Assessment.status != "draft")
                                     .order_by(Assessment.published_at.desc())))
        recent = assessments[:6][::-1]
        stats = {aid: (n, c, p) for aid, n, c, p in s.execute(
            select(Submission.assessment_id, func.count(Submission.id),
                   func.coalesce(func.sum(case((Submission.is_correct.is_(True), 1), else_=0)), 0),
                   func.count(func.distinct(Submission.intern_id)))
            .where(Submission.assessment_id.in_([a.id for a in recent])).group_by(Submission.assessment_id))} \
            if recent else {}
        perf = []
        for a in recent:
            n, c, p = stats.get(a.id, (0, 0, 0))
            perf.append({"id": a.id, "title": a.title, "participants": p, "submissions": n,
                         "accuracy": round(100 * c / n, 1) if n else 0})
        return {"perf": perf, "active": sum(1 for a in assessments if state_of(a) == "active"),
                "total": s.scalar(select(func.count(Assessment.id))),
                "interns": s.scalar(select(func.count(User.id)).where(User.role == "intern",
                                                                       User.is_active.is_(True)))}

    def rooms_part(s):
        rooms = list(s.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True))))
        return {"states": list(room_states(s, rooms).values()),
                "utilization": rooms_router.utilization(days=7, _=admin, db=s)}

    def misc_part(s):
        return {"company": company_dict(s),
                "activity": [activity_out(a) for a in s.scalars(select(ActivityLog).order_by(ActivityLog.id.desc())
                                                                 .limit(12))]}

    def attendance_part(s):
        return {"today": attendance_router.daily_summary(day=None, _=admin, db=s),
                "trend": attendance_router.trend(days=14, _=admin, db=s)}

    r = _in_parallel(att=attendance_part, asm=assessments_part, rooms=rooms_part, misc=misc_part)
    response.headers["Server-Timing"] = r["_timing"]
    today, states, company = r["att"]["today"], r["rooms"]["states"], r["misc"]["company"]
    return {
        "kpis": {
            "total_employees": company["registered_headcount"],
            "reported_headcount": company["reported_headcount"],
            "present_today": today["present"], "full_today": today["full"], "partial_today": today["partial"],
            "absent_today": today["absent"], "pending_today": today["pending"],
            "attendance_rate": today["attendance_rate"], "is_working_day": today["is_working_day"],
            "active_assessments": r["asm"]["active"],
            "total_assessments": r["asm"]["total"],
            "total_interns": r["asm"]["interns"],
            "rooms_total": len(states), "rooms_available": states.count("available"),
            "rooms_occupied": states.count("occupied"), "rooms_reserved": states.count("reserved"),
            "open_positions": company["open_positions"],
        },
        "attendance_trend": r["att"]["trend"],
        "assessment_performance": r["asm"]["perf"],
        "room_utilization": r["rooms"]["utilization"],
        "recent_activity": r["misc"]["activity"],
        "company_name": company["name"],
    }


@router.get("/api/dashboard/trainer", summary="Trainer dashboard metrics")
def trainer_dashboard(user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    stmt = select(Assessment).order_by(Assessment.created_at.desc())
    if user.role == "trainer":
        stmt = stmt.where(Assessment.created_by == user.id)
    items = list(db.scalars(stmt))
    ids = [a.id for a in items] or [-1]
    subs = list(db.scalars(select(Submission).where(Submission.assessment_id.in_(ids))
                           .order_by(Submission.submitted_at.desc())))
    perf = []
    for a in items[:8][::-1]:
        mine = [s for s in subs if s.assessment_id == a.id]
        perf.append({"id": a.id, "title": a.title, "submissions": len(mine),
                     "participants": len({s.intern_id for s in mine}),
                     "accuracy": round(100 * sum(s.is_correct for s in mine) / len(mine), 1) if mine else 0})
    recent_ids = [s.id for s in subs[:10]]
    if recent_ids:
        list(db.scalars(select(Submission).where(Submission.id.in_(recent_ids)).options(
            selectinload(Submission.intern),
            selectinload(Submission.option).selectinload(AnswerOption.question).selectinload(Question.assessment))))
    return {
        "kpis": {
            "total_assessments": len(items), "drafts": sum(a.status == "draft" for a in items),
            "active": sum(state_of(a) == "active" for a in items),
            "submissions": len(subs), "participants": len({s.intern_id for s in subs}),
            "accuracy": round(100 * sum(s.is_correct for s in subs) / len(subs), 1) if subs else None,
            "total_interns": db.scalar(select(func.count(User.id)).where(User.role == "intern",
                                                                          User.is_active.is_(True))),
        },
        "performance": perf,
        "rooms": _rooms_snapshot(db, user),
        "recent": [{"intern": s.intern.full_name, "assessment": s.option.question.assessment.title,
                    "question": s.option.question.position + 1, "letter": s.option.letter,
                    "is_correct": s.is_correct, "submitted_at": iso_utc(s.submitted_at)} for s in subs[:10]],
    }


def _rooms_snapshot(db: Session, user: User) -> dict:
    """Live room availability plus the user's own upcoming bookings (trainer dashboard)."""
    now = now_utc()
    states = list(room_states(db, list(db.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True))))).values())
    mine = list(db.scalars(select(RoomBooking).where(RoomBooking.created_by == user.id,
                                                     RoomBooking.status == "confirmed", RoomBooking.end_at > now)
                           .order_by(RoomBooking.start_at).limit(5)))
    return {
        "total": len(states), "available": states.count("available"), "occupied": states.count("occupied"),
        "reserved": states.count("reserved"),
        "my_upcoming": [booking_out(b, user) for b in mine],
        "my_upcoming_count": db.scalar(select(func.count(RoomBooking.id)).where(
            RoomBooking.created_by == user.id, RoomBooking.status == "confirmed", RoomBooking.end_at > now)),
    }


# --------------------------------------------------------------------------- AI
class AssistantIn(BaseModel):
    message: str = Field(..., min_length=3, max_length=1000)


class Intent(BaseModel):
    intent: Literal["company_update", "room_search", "other"]
    reason: str = Field("", max_length=300)


@router.get("/api/ai/status", summary="Configured AI provider (no secrets)")
def get_ai_status(_: User = Depends(get_current_user)):
    return ai_status()


class Ping(BaseModel):
    ok: bool
    message: str = Field(..., max_length=200)


@router.post("/api/ai/test", summary="Send a tiny test prompt to the configured provider (admin)")
def ai_test(_: User = Depends(require_admin)):
    r = generate_structured('Reply with {"ok": true, "message": "<a short greeting>"}.', Ping, temperature=0)
    return {"ok": r.data.ok, "message": r.data.message, "provider": r.provider, "model": r.model,
            "latency_ms": r.latency_ms, "fallback": r.fallback}


_ROOM_WORDS = re.compile(r"\b(room|rooms|meeting|book|booking|conference|projector|whiteboard|seats?|boardroom|"
                         r"cabin|huddle|available|availability|slot)\b", re.I)
_COMPANY_WORDS = re.compile(r"\b(employees?|joined|headcount|staff|branch(es)?|office|services?|hiring|hire|vacanc|"
                            r"openings?|positions?|website|description|contact|phone|email|address)\b", re.I)


class _Routed:
    provider = "rules"
    model = "keyword router"


def _route_request(message: str):
    """Pick the workflow. Clear cases are routed by keywords so the text never leaves the server; ambiguous ones are
    classified by the local model only (the message may contain private company information)."""
    room, company = bool(_ROOM_WORDS.search(message)), bool(_COMPANY_WORDS.search(message))
    if room != company:
        return ("room_search" if room else "company_update"), _Routed()
    try:
        r = generate_structured(
            "Classify the administrator's request for a workplace platform.\n"
            "- company_update: changes to company profile: headcount, new employees joined, branches, services, "
            "hiring/open positions, contact info, description, website.\n"
            "- room_search: finding or booking a meeting room / checking room availability.\n"
            "- other: anything else.\n"
            f"Request: <<<{message}>>>", Intent, temperature=0, sensitivity="private")
        return r.data.intent, r
    except AIError:
        return ("room_search" if room else "other"), _Routed()


@router.post("/api/ai/assistant", summary="AI command centre: routes a request to the right workflow "
                                        "(admin: company + rooms; trainer: rooms)")
def assistant(body: AssistantIn, request: Request, admin: User = Depends(require_staff_trainer),
              db: Session = Depends(get_db)):
    intent, routed = _route_request(body.message)
    if intent == "company_update" and admin.role != "admin":
        return {"intent": "other", "message": "Company information can only be updated by an administrator. "
                                              "I can help you find and book an available meeting room.",
                "provider": routed.provider, "model": routed.model}
    if intent == "company_update":
        proposal = company_router.propose(company_router.InstructionIn(instruction=body.message), request,
                                          admin=admin, db=db)
        return {"intent": intent, "proposal": proposal}
    if intent == "room_search":
        out = rooms_router.ai_find_rooms(db, body.message, request)
        audit(db, admin, "ai.room_search", f"AI room search: {body.message[:120]}", entity_type="room",
              request=request)
        db.commit()
        return {"intent": intent, "rooms": out}
    return {"intent": "other", "message": "I can update company information (headcount, branches, services, "
                                          "hiring) or find available meeting rooms. Try one of the examples.",
            "provider": routed.provider, "model": routed.model}


# --------------------------------------------------------------------------- settings
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Window(BaseModel):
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


class SettingsIn(BaseModel):
    attendance_windows: list[Window] | None = Field(None, min_length=1, max_length=6)
    working_days: list[int] | None = None
    geofence_policy: Literal["reject", "flag"] | None = None
    max_gps_accuracy_m: int | None = Field(None, ge=10, le=2000)
    public_app_url: str | None = Field(None, max_length=200)


@router.get("/api/settings", summary="Application settings (admin)")
def get_settings_route(request: Request, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = get_settings()
    return {
        "attendance_windows": get_setting(db, "attendance_windows"),
        "working_days": get_setting(db, "working_days"),
        "working_hours": get_setting(db, "working_hours"),
        "geofence_policy": get_setting(db, "geofence_policy"),
        "max_gps_accuracy_m": get_setting(db, "max_gps_accuracy_m"),
        "public_app_url": get_setting(db, "public_app_url") or "",
        "public_app_url_env": s.public_app_url or None,
        "effective_public_url": public_base_url(request),
        "timezone": s.timezone, "environment": s.app_env, "cors_origins": s.origins,
        "ai": ai_status(),
    }


@router.put("/api/settings", summary="Update application settings (admin)")
def put_settings(body: SettingsIn, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    data = body.model_dump(exclude_none=True)
    if "attendance_windows" in data:
        wins = sorted(data["attendance_windows"], key=lambda w: w["start"])
        for w in wins:
            if w["end"] <= w["start"]:
                raise HTTPException(422, f"Window '{w['label']}' must end after it starts.")
        for a, b in zip(wins, wins[1:]):
            if b["start"] < a["end"]:
                raise HTTPException(422, f"Windows '{a['label']}' and '{b['label']}' overlap.")
        if len({w["key"] for w in wins}) != len(wins):
            raise HTTPException(422, "Window keys must be unique.")
        data["attendance_windows"] = wins
    if "working_days" in data and not all(0 <= d <= 6 for d in data["working_days"]):
        raise HTTPException(422, "Working days must be 0 (Mon) – 6 (Sun).")
    if "public_app_url" in data:
        url = data["public_app_url"].strip().rstrip("/")
        if url and not re.match(r"^https?://[^\s/]+(:\d+)?(/[^\s]*)?$", url):
            raise HTTPException(422, "Public URL must look like https://intelliscan.example.com")
        data["public_app_url"] = url
    for k, v in data.items():
        set_setting(db, k, v)
    audit(db, admin, "settings.updated", "Updated settings: " + ", ".join(data), entity_type="settings",
          details=data, request=request)
    db.commit()
    return get_settings_route(request, admin, db)


# --------------------------------------------------------------------------- QR tools
class EncodeIn(BaseModel):
    data: str = Field(..., min_length=1, max_length=2000)
    size: int = Field(10, ge=2, le=40)
    level: Literal["L", "M", "Q", "H"] = "M"
    fill: str = "#0B1530"
    back: str = "#FFFFFF"
    border: int = Field(2, ge=1, le=8)


@router.post("/api/qr/encode", summary="QR encoder: text/URL to PNG")
def encode(body: EncodeIn, _: User = Depends(get_current_user)):
    try:
        png = make_png(body.data, box_size=body.size, level=body.level, fill=body.fill, back=body.back,
                       border=body.border)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(png, media_type="image/png")


class ResolveIn(BaseModel):
    payload: str = Field(..., min_length=1, max_length=2000)


@router.post("/api/qr/resolve", summary="QR decoder: identify what a scanned QR refers to")
def resolve(body: ResolveIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    kind = qr_kind(body.payload)
    token = extract_token(body.payload)
    if kind in ("e", None):
        e = db.scalar(select(Employee).where(Employee.qr_token == token))
        if e:
            return {"type": "employee", "path": f"/e/{token}", "label": f"{e.full_name} · {e.designation}",
                    "is_own": bool(user.employee and user.employee.id == e.id)}
    if kind in ("s", None):
        st = db.scalar(select(InternProfile).where(InternProfile.qr_token == token))
        if st:
            return {"type": "intern", "path": f"/s/{token}", "label": f"{st.full_name} · {st.intern_code}",
                    "is_own": st.user_id == user.id}
    if kind in ("r", None):
        r = db.scalar(select(MeetingRoom).where(MeetingRoom.qr_token == token))
        if r:
            return {"type": "room", "path": f"/r/{token}", "label": f"{r.name} · Room {r.room_number}"}
    if kind in ("a", None):
        o = db.scalar(select(AnswerOption).where(AnswerOption.qr_token == token))
        if o:
            # The option letter only (what is printed beside the code); never whether it is correct.
            return {"type": "answer", "path": f"/a/{token}", "letter": o.letter,
                    "question": o.question.position + 1,
                    "label": f"{o.question.assessment.title} · Q{o.question.position + 1}"}
    if kind == "q":
        code = question_codes.read_code(token, now_utc())
        q = db.get(Question, code[0]) if code else None
        if q:
            return {"type": "question", "path": f"/q/{token}", "question": q.position + 1,
                    "label": f"{q.assessment.title} · Q{q.position + 1}"}
    if kind in ("t", None):
        from ..services.room_tickets import ticket_token_from
        tok = ticket_token_from(body.payload) if kind == "t" else (token if 16 <= len(token) <= 64 else None)
        b = db.scalar(select(RoomBooking).where(RoomBooking.ticket_token == tok)) if tok else None
        if b:
            return {"type": "ticket", "path": f"/t/{tok}", "label": f"Booking ticket · Room {b.room.room_number}",
                    "is_own": b.created_by == user.id}
        if kind == "t":
            return {"type": "ticket", "path": f"/t/{tok}" if tok else None, "label": "Booking ticket"}
    is_url = bool(re.match(r"^https?://", body.payload.strip()))
    return {"type": "url" if is_url else "text", "path": None, "label": body.payload[:200]}
