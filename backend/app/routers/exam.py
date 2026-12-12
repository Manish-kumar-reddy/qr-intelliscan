"""Secure mobile exams and live monitoring: the participant's attempt, the trainer's dashboard and the WebSocket.

Nothing sent to a participant ever contains a correct answer, an explanation or another person's data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..database import SessionLocal, get_db
from ..models import Assessment, AssessmentAttempt, AttemptAnswer, ProctorAction, ProctorEvent, Question, User
from ..security import get_current_user, require_roles, require_staff_trainer, user_from_token
from ..services import assessment_sessions as sess
from ..services import attempts as svc
from ..services import exam_settings as xs
from ..services.realtime import Conn, commit, hub
from ..utils import audit, iso_ms, iso_utc, now_utc
from . import assessments as ar

router = APIRouter(tags=["Mobile exam & live monitoring"])
log = logging.getLogger("qr_intelliscan.exam")
require_participant = require_roles(*sess.PARTICIPANT_ROLES)


# --------------------------------------------------------------------------- schemas
class EventIn(BaseModel):
    uid: str = Field(..., min_length=6, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    kind: Literal["page_hidden", "page_left", "fullscreen_exit", "focus_lost"]
    ago_ms: int = Field(..., ge=0)
    duration_ms: int | None = Field(None, ge=0)


class TabIn(BaseModel):
    tab: str = Field(..., min_length=6, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")


class JoinIn(TabIn):
    touch_points: int = Field(0, ge=0, le=100)
    events: list[EventIn] = Field(default_factory=list, max_length=100)


class AnswerIn(BaseModel):
    question_id: int
    option_id: int | None = None
    marked: bool = False
    final: bool = False


class AnswersIn(TabIn):
    items: list[AnswerIn] = Field(default_factory=list, max_length=100)


class HeartbeatIn(TabIn):
    visible: bool = True
    open_uids: list[str] = Field(default_factory=list, max_length=10)
    events: list[EventIn] = Field(default_factory=list, max_length=100)
    late: bool = False


class BeaconIn(TabIn):
    key: str = Field(..., min_length=10, max_length=64)
    events: list[EventIn] = Field(..., max_length=100)


class WarnIn(BaseModel):
    message: str | None = Field(None, max_length=300)


class TerminateIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class DecisionIn(BaseModel):
    action: Literal["approve", "flag", "disqualify", "restore"]
    reason: str | None = Field(None, max_length=500)


# --------------------------------------------------------------------------- participant: helpers
def _mine(db: Session, aid: int, user: User) -> Assessment:
    a = ar._get(db, aid)
    if a.status == "draft":
        raise HTTPException(404, "Assessment not found.")
    sess.assert_participant(db, a, user)
    return a


def _state(db: Session, a: Assessment, att: AssessmentAttempt | None, at) -> dict:
    """What the exam screen needs to stay in step with the server (returned by every participant call)."""
    out = {"server_now": iso_ms(at), "state": ar.state_of(a, at), "attempt": None, "warnings": []}
    if att is None:
        return out
    out["attempt"] = {
        "id": att.id, "status": att.status, "started_at": iso_utc(att.started_at),
        "deadline_at": iso_ms(att.deadline_at), "finished_at": iso_utc(att.finished_at), "end_reason": att.end_reason,
        "end_label": svc.END_LABEL.get(att.end_reason), "end_note": att.end_note, "switches": att.switch_count,
        "warnings": att.warnings, "outside_ms": att.outside_ms}
    if att.status == "in_progress":
        out["warnings"] = [{"id": w.id, "kind": w.kind, "message": w.reason, "by_trainer": w.actor_id is not None,
                            "at": iso_utc(w.created_at)}
                           for w in db.scalars(select(ProctorAction).where(
                               ProctorAction.attempt_id == att.id, ProctorAction.seen_at.is_(None),
                               ProctorAction.kind.in_(("warning", "final_warning"))).order_by(ProctorAction.id))]
    return out


def _paper(db: Session, a: Assessment, att: AssessmentAttempt) -> list[dict]:
    """The questions in this person's order. Never includes which option is correct."""
    qs = {q.id: q for q in a.questions}
    saved = {x.question_id: x for x in db.scalars(select(AttemptAnswer).where(AttemptAnswer.attempt_id == att.id))}
    layout = att.layout or svc.make_layout(a, {"shuffle_questions": False, "shuffle_options": False})
    out = []
    for qid in layout["q"]:
        q = qs.get(qid)
        if q is None:
            continue
        opts = {o.id: o for o in q.options}
        x = saved.get(qid)
        out.append({"id": q.id, "number": len(out) + 1, "text": q.text,
                    "options": [{"id": oid, "text": opts[oid].text} for oid in layout["o"].get(str(qid), list(opts))
                                if oid in opts],
                    "option_id": x.option_id if x else None, "marked": bool(x and x.marked),
                    "locked": bool(x and x.locked)})
    return out


def _current(db: Session, a: Assessment, user: User, tab: str, at) -> AssessmentAttempt:
    """Lock the attempt and check that it may still be changed from this tab."""
    att = svc.find(db, a.id, user.id)
    if att is None:
        raise HTTPException(409, {"reason": "not_started", "message": "Start the assessment first."})
    att = svc.lock(db, att.id)
    if att.status == "in_progress" and att.deadline_at and at >= att.deadline_at:
        svc.finish(db, a, att.id, "time_up", at)
        commit(db)
    elif att.status == "in_progress" and ar.state_of(a, at) == "ended":
        svc.finish(db, a, att.id, "assessment_ended", at)
        commit(db)
    if att.status != "in_progress":
        state = _state(db, a, att, at)
        db.rollback()
        raise HTTPException(409, {"reason": "ended", "message": f"{state['attempt']['end_label']}. No more answers are "
                                  "accepted; your saved answers were kept.", "exam": state})
    if a.mode == "mobile" and att.tab_id != tab:
        svc.note_second_tab(db, att, tab, at)
        commit(db)
        raise HTTPException(409, {"reason": "other_tab", "message": "This exam is open in another tab or on another "
                                  "device. Only the newest one can answer."})
    return att


# --------------------------------------------------------------------------- participant: endpoints
@router.get("/api/exam/active", summary="Assessments that are running for me now (participants)")
def active(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"items": _active(db, user)}


def _active(db: Session, user: User) -> list[dict]:
    if user.role not in sess.PARTICIPANT_ROLES:
        return []
    at = now_utc()
    done = set(db.scalars(select(AssessmentAttempt.assessment_id).where(AssessmentAttempt.user_id == user.id,
                                                                        AssessmentAttempt.status != "in_progress")))
    out = []
    for a in db.scalars(select(Assessment).where(Assessment.status == "published", Assessment.announced_at.is_not(None))
                        .options(selectinload(Assessment.questions), selectinload(Assessment.creator))):
        if a.id not in done and ar.state_of(a, at) == "active" and sess.is_participant(db, a, user):
            out.append(ar.active_out(a))
    return out


@router.get("/api/exam/{aid}", summary="Exam introduction and my attempt state (no questions)")
def intro(aid: int, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    a = _mine(db, aid, user)
    at = now_utc()
    return {**_state(db, a, svc.find(db, a.id, user.id), at), "id": a.id, "title": a.title,
            "description": a.description, "mode": a.mode or "qr", "topic": a.topic, "settings": xs.public(a),
            "question_count": len(a.questions), "starts_at": iso_utc(a.starts_at), "ends_at": iso_utc(a.ends_at),
            "created_by": a.creator.full_name if a.creator else None}


@router.post("/api/exam/{aid}/join", summary="Start or continue my attempt (the newest tab takes over)")
def join(aid: int, body: JoinIn, request: Request, user: User = Depends(require_participant),
         db: Session = Depends(get_db)):
    a = _mine(db, aid, user)
    at = now_utc()
    mobile = a.mode == "mobile"
    att = svc.find(db, a.id, user.id)
    if att is None:
        st = ar.state_of(a, at)
        if st != "active" or a.results_released and mobile:
            raise HTTPException(409, {"reason": st, "message": f"“{a.title}” has not started yet." if st == "scheduled"
                                      else f"“{a.title}” has ended."})
        if mobile and xs.of(a)["mobile_only"] and not svc.looks_mobile(request.headers.get("user-agent", ""),
                                                                      body.touch_points):
            raise HTTPException(403, {"reason": "mobile_only", "message": "Your trainer allows this assessment on "
                                      "phones and tablets only. Sign in on your phone to take it."})
        try:
            att = svc.create(db, a, user.id, at)
            if mobile:
                audit(db, user, "assessment.attempt_started", f"Started “{a.title}”", entity_type="assessment",
                      entity_id=a.id, request=request)
            commit(db)
        except IntegrityError:                         # two taps or two devices: the same single attempt is used
            db.rollback()
            a = _mine(db, aid, user)
            att = svc.find(db, a.id, user.id)
    att = svc.lock(db, att.id)
    if att.status == "in_progress" and (att.deadline_at and at >= att.deadline_at or ar.state_of(a, at) == "ended"):
        svc.finish(db, a, att.id, "time_up" if att.deadline_at and at >= att.deadline_at else "assessment_ended", at)
    if att.status == "in_progress":
        att.tab_id = body.tab
        db.flush()
        svc.record(db, a, att, [e.model_dump() for e in body.events], at, late=True)
        svc.touch(db, a, att, at, True, set())
    commit(db)
    out = {**_state(db, a, att, at), "id": a.id, "title": a.title, "mode": a.mode or "qr", "settings": xs.public(a),
           "report_key": att.report_key, "heartbeat_s": svc.HEARTBEAT_S,
           "participant": next(iter(svc.people(db, a, {user.id}).values()), None)}
    if mobile and att.status == "in_progress":
        out["questions"] = _paper(db, a, att)
    return out


@router.put("/api/exam/{aid}/answers", summary="Autosave answers (mobile exam)")
def answers(aid: int, body: AnswersIn, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    a = _mine(db, aid, user)
    if a.mode != "mobile":
        raise HTTPException(409, "Answers of this assessment are scanned from QR codes.")
    at = now_utc()
    att = _current(db, a, user, body.tab, at)
    result = svc.save_answers(db, a, att, [x.model_dump() for x in body.items], at)
    att.last_seen_at = at
    commit(db)
    return {**result, **_state(db, a, att, at)}


@router.post("/api/exam/{aid}/heartbeat", summary="I am still here + monitoring events (idempotent per event)")
def heartbeat(aid: int, body: HeartbeatIn, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    a = _mine(db, aid, user)
    at = now_utc()
    att = _current(db, a, user, body.tab, at)
    if att.tab_id == body.tab:                         # QR mode: only the newest scanner tab is monitored
        svc.record(db, a, att, [e.model_dump() for e in body.events], at, late=body.late)
        svc.touch(db, a, att, at, body.visible, set(body.open_uids))
    commit(db)
    return _state(db, a, att, at)


@router.post("/api/exam/report", summary="Monitoring events from navigator.sendBeacon (page is closing)")
async def report(request: Request):
    """sendBeacon cannot set headers, so this accepts text/plain JSON with the attempt's report key, which can do
    nothing except report incidents for that one attempt."""
    raw = await request.body()
    if len(raw) > 32768:
        raise HTTPException(413, "Too large.")
    try:
        body = BeaconIn.model_validate(json.loads(raw))
    except (ValueError, ValidationError):
        raise HTTPException(422, "Invalid report.") from None

    def store() -> None:
        with SessionLocal() as db:
            att = db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.report_key == body.key))
            if att is None:
                return
            a = svc.load(db, att.assessment_id)
            att = svc.lock(db, att.id)
            if att.tab_id == body.tab:                 # reports of a replaced tab are ignored
                at = now_utc()
                svc.record(db, a, att, [e.model_dump() for e in body.events], at)
                if att.status == "in_progress":
                    att.page_state = "hidden"
            commit(db)
    await asyncio.to_thread(store)
    return Response(status_code=204)


@router.post("/api/exam/{aid}/submit", summary="Submit my exam (final)")
def submit(aid: int, body: AnswersIn, request: Request, user: User = Depends(require_participant),
           db: Session = Depends(get_db)):
    a = _mine(db, aid, user)
    if a.mode != "mobile":
        raise HTTPException(409, "Answers of this assessment are scanned from QR codes.")
    at = now_utc()
    att = _current(db, a, user, body.tab, at)
    if body.items:
        svc.save_answers(db, a, att, [x.model_dump() for x in body.items], at)
    svc.finish(db, a, att.id, "submitted", at)
    audit(db, user, "assessment.attempt_submitted", f"Submitted “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    commit(db)
    return _state(db, a, att, at)


@router.post("/api/exam/{aid}/warnings/{wid}/seen", summary="I have read this warning")
def warning_seen(aid: int, wid: int, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    w = db.get(ProctorAction, wid)
    if not w or w.user_id != user.id or w.assessment_id != aid:
        raise HTTPException(404, "Warning not found.")
    w.seen_at = w.seen_at or now_utc()
    commit(db)
    return {"ok": True}


# --------------------------------------------------------------------------- trainer
def _managed(db: Session, aid: int, user: User) -> Assessment:
    a = ar._managed(db, aid, user)
    ar.settle(db)
    if a.status == "draft":
        raise HTTPException(409, "Publish the assessment first.")
    return a


def _attempt(db: Session, a: Assessment, uid: int) -> AssessmentAttempt:
    att = svc.find(db, a.id, uid)
    if att is None:
        raise HTTPException(404, "This person has not joined the assessment.")
    return svc.lock(db, att.id)


@router.get("/api/assessments/{aid}/monitor", summary="Live dashboard: totals and one row per participant (trainer)")
def monitor(aid: int, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    st = ar.state_of(a, at)
    rows = svc.rows(db, a, at, ended=st == "ended")
    ends = a.ends_at or max((r["deadline_at"] for r in rows if r["deadline_at"]), default=None)
    return {"server_now": iso_ms(at), "id": a.id, "title": a.title, "mode": a.mode or "qr", "state": st,
            "status": a.status, "settings": xs.of(a), "audience_summary": sess.audience_summary(a),
            "begun": ar.has_begun(a, at), "announced_at": iso_utc(a.announced_at), "question_count": len(a.questions),
            "ends_at": ends if isinstance(ends, str) or ends is None else iso_ms(ends),
            "results_released": a.results_released, "totals": svc.totals(rows), "official": svc.official(rows),
            "people": rows}


@router.get("/api/assessments/{aid}/monitor/{uid}", summary="One participant: incidents, warnings, decisions")
def monitor_person(aid: int, uid: int, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    row = next((r for r in svc.rows(db, a, at, ended=ar.state_of(a, at) == "ended") if r["user_id"] == uid), None)
    if row is None:
        raise HTTPException(404, "This person is not assigned to the assessment.")
    return {**row, **history(db, row["attempt_id"])}


def history(db: Session, attempt_id: int | None) -> dict:
    ev = db.scalars(select(ProctorEvent).where(ProctorEvent.attempt_id == (attempt_id or -1))
                    .order_by(ProctorEvent.started_at, ProctorEvent.id))
    ac = db.scalars(select(ProctorAction).where(ProctorAction.attempt_id == (attempt_id or -1))
                    .options(selectinload(ProctorAction.actor)).order_by(ProctorAction.id))
    return {"events": [svc.event_out(e) for e in ev], "actions": [svc.action_out(x) for x in ac]}


@router.post("/api/assessments/{aid}/announce", summary="Call the participants again (opens the assessment page)")
def announce(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    if ar.state_of(a, at) != "active":
        raise HTTPException(409, "The assessment is not open.")
    a.announced_at = a.announced_at or at
    n = ar.call_participants(db, a, again=True)
    audit(db, user, "assessment.called", f"Called the participants of “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    commit(db)
    return {"notified": n, "assigned": len(sess.assigned_ids(db, a))}


@router.post("/api/assessments/{aid}/people/{uid}/warn", summary="Send a warning to one participant")
def warn(aid: int, uid: int, body: WarnIn, request: Request, user: User = Depends(require_staff_trainer),
         db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    att = _attempt(db, a, uid)
    if att.status != "in_progress":
        raise HTTPException(409, "This attempt has already ended.")
    text = (body.message or "").strip() or "Your trainer asks you to stay on the assessment page."
    svc.warn(db, a, att, user, text, now_utc())
    audit(db, user, "assessment.warning", f"Warned {att.user.full_name} in “{a.title}”: {text}",
          entity_type="assessment", entity_id=a.id, request=request)
    commit(db)
    return {"ok": True, "warnings": att.warnings}


@router.post("/api/assessments/{aid}/people/{uid}/terminate", summary="End one participant's attempt now")
def terminate(aid: int, uid: int, body: TerminateIn, request: Request, user: User = Depends(require_staff_trainer),
              db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    att = _attempt(db, a, uid)
    if not svc.finish(db, a, att.id, "trainer_terminated", now_utc(), actor=user, note=body.reason.strip(),
                      request=request):
        db.rollback()
        raise HTTPException(409, "This attempt has already ended.")
    commit(db)
    return {"ok": True}


@router.post("/api/assessments/{aid}/people/{uid}/decision", summary="Approve, flag, disqualify or restore a result")
def decision(aid: int, uid: int, body: DecisionIn, request: Request, user: User = Depends(require_staff_trainer),
             db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    if svc.find(db, a.id, uid) is None:
        # Took part before attempts were recorded: create the record the decision is attached to.
        row = next((r for r in svc.rows(db, a, at, ended=ar.state_of(a, at) == "ended") if r["user_id"] == uid), None)
        if row is None or row["result"] is None:
            raise HTTPException(409, "This person has no finished result to decide on.")
        att = svc.create(db, a, uid, at)
        att.status, att.end_reason, att.finished_at = "submitted", "assessment_ended", at
        db.flush()
    att = _attempt(db, a, uid)
    svc.decide(db, a, att, body.action, body.reason, user, at, request)
    commit(db)
    return {"ok": True, "decision": att.decision}


# --------------------------------------------------------------------------- reports
MEDIA = {"csv": "text/csv; charset=utf-8", "pdf": "application/pdf",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def _file(data: bytes, title: str, fmt: str, prefix: str) -> Response:
    name = "".join(c if c.isascii() and c.isalnum() else "_" for c in title)[:40]
    return Response(data, media_type=MEDIA[fmt], headers={
        "Content-Disposition": f'attachment; filename="{prefix}_{name}.{fmt}"', "Cache-Control": "no-store"})


@router.get("/api/assessments/{aid}/report.{fmt}", summary="Assessment report as PDF, Excel or CSV (trainer)")
def report_file(aid: int, fmt: Literal["csv", "xlsx", "pdf"], request: Request,
                user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    from ..services import assessment_reports as rep
    a = _managed(db, aid, user)
    data = getattr(rep, f"as_{fmt}")(rep.build(db, a, now_utc()))
    audit(db, user, "assessment.exported", f"Exported the {fmt.upper()} report of “{a.title}”",
          entity_type="assessment", entity_id=a.id, request=request)
    commit(db)
    return _file(data, a.title, fmt, "report")


@router.get("/api/assessments/{aid}/people/{uid}/report.pdf", summary="One participant's report as PDF (trainer)")
def person_file(aid: int, uid: int, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    from ..services import assessment_reports as rep
    a = _managed(db, aid, user)
    r = rep.build(db, a, now_utc())
    row = next((x for x in r["people"] if x["user_id"] == uid), None)
    if row is None:
        raise HTTPException(404, "This person is not assigned to the assessment.")
    audit(db, user, "assessment.exported", f"Exported {row['full_name']}'s report of “{a.title}”",
          entity_type="assessment", entity_id=a.id, request=request)
    commit(db)
    return _file(rep.person_pdf(r, row), f"{a.title} {row['code']}", "pdf", "report")


# --------------------------------------------------------------------------- WebSocket
AUTH_TIMEOUT_S = 10
RECHECK_S = 60


def _origin_ok(ws: WebSocket) -> bool:
    """Browsers always send Origin: accept our own site(s) only. Non-browser clients still need a valid token."""
    origin = (ws.headers.get("origin") or "").rstrip("/")
    s = get_settings()
    if not origin or origin in {o.rstrip("/") for o in s.origins} or "*" in s.origins:
        return True
    host = ws.headers.get("x-forwarded-host") or ws.headers.get("host") or ""
    return origin.split("://")[-1] == host or not s.is_production


@router.websocket("/api/live/ws")
async def live_socket(ws: WebSocket):
    """First message: {"type": "auth", "token": <access token>} (never in the URL, which would be logged).
    Then the server pushes; trainers may send {"type": "watch", "assessment_id": n}."""
    if not _origin_ok(ws):
        await ws.close(code=4403)
        return
    await ws.accept()

    def check(token: str) -> dict:
        with SessionLocal() as db:
            u = user_from_token(db, token)
            return {"id": u.id, "role": u.role, "active": _active(db, u)}

    def may_watch(uid: int, aid: int) -> bool:
        with SessionLocal() as db:
            u, a = db.get(User, uid), db.get(Assessment, aid)
            return bool(u and a and u.role in ("admin", "trainer") and (u.role == "admin" or a.created_by == u.id))

    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S))
        token = str(first.get("token") or "") if isinstance(first, dict) and first.get("type") == "auth" else ""
        me = await asyncio.to_thread(check, token)
    except WebSocketDisconnect:
        return
    except (HTTPException, ValueError, asyncio.TimeoutError):
        await ws.close(code=4401)
        return
    conn = Conn(me["id"], me["role"], asyncio.get_running_loop())
    hub.add(conn)

    async def sender():
        while True:
            await ws.send_json(await conn.queue.get())

    async def rechecker():                              # expired session, changed password or deactivated account
        while True:
            await asyncio.sleep(RECHECK_S)
            try:
                await asyncio.to_thread(check, token)
            except HTTPException:
                await ws.close(code=4401)
                return

    async def receiver():
        seen, since = 0, time.monotonic()
        while True:
            text = await ws.receive_text()
            if time.monotonic() - since > 10:
                seen, since = 0, time.monotonic()
            seen += 1
            if seen > 60 or len(text) > 2000:
                await ws.close(code=4429)
                return
            try:
                msg = json.loads(text)
                kind = msg.get("type")
                aid = int(msg.get("assessment_id") or 0)
            except (ValueError, AttributeError, TypeError):
                continue
            if kind == "ping":
                conn.push({"type": "pong"})
            elif kind == "watch" and await asyncio.to_thread(may_watch, conn.user_id, aid):
                conn.watching.add(aid)
                conn.push({"type": "watching", "assessment_id": aid})
            elif kind == "unwatch":
                conn.watching.discard(aid)

    tasks: list[asyncio.Task] = []
    try:
        await ws.send_json({"type": "hello", "server_now": iso_ms(now_utc()), "active": me["active"]})
        tasks = [asyncio.create_task(x()) for x in (sender, rechecker, receiver)]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.remove(conn)
        for t in tasks:
            t.add_done_callback(lambda x: x.cancelled() or x.exception())      # a disconnect is a normal ending
            t.cancel()
