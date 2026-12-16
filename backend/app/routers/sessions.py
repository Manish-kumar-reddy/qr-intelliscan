"""Reusable assessment sessions (Run again, Duplicate, session history, participants) and authorised rescans."""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Assessment, AssessmentAttempt, Employee, Question, RescanGrant, InternProfile, Submission, User
from ..security import get_current_user, require_roles, require_staff_trainer
from ..services import assessment_sessions as sess
from ..services import audience as aud_svc
from ..services import exam_settings as xs
from ..services.realtime import commit as commit_push
from ..utils import audit, iso_utc, legacy_term, now_utc
from . import assessments as ar
from . import groups

router = APIRouter(tags=["Assessment sessions & rescans"])
require_participant = require_roles(*sess.PARTICIPANT_ROLES)


# --------------------------------------------------------------------------- schemas
class AudienceIn(BaseModel):
    mode: Annotated[Literal["all", "batches", "programs", "interns", "everyone", "employees", "departments", "people", "custom"], BeforeValidator(legacy_term)] = "all"
    values: list[str | int] = Field(default_factory=list, max_length=2000)
    # mode "custom": any combination of these, without duplicates (see services/audience.py)
    employees: bool = False
    interns: bool = False
    groups: list[int] = aud_svc.Ids
    people: list[int] = aud_svc.Ids
    departments: list[str] = aud_svc.Ids
    batches: list[str] = aud_svc.Ids
    programs: list[str] = aud_svc.Ids
    exclude: list[int] = aud_svc.Ids


class PreviewIn(AudienceIn):
    assessment_id: int | None = None


class RunAgainIn(BaseModel):
    """Everything left out stays as it was in the session that is run again. Questions and answers are always the same."""
    label: str | None = Field(None, max_length=120)
    title: str | None = Field(None, min_length=3, max_length=200)
    description: str | None = Field(None, max_length=2000)
    mode: Literal["qr", "mobile"] | None = None
    exam_settings: xs.ExamSettingsIn | None = None
    timers: list[Annotated[int, Field(ge=1, le=ar.MAX_DURATION_S)]] | None = Field(
        None, max_length=100, description="Seconds for each question, in order")
    audience: AudienceIn | None = None
    delivery: Literal["self_paced", "live", "timed"] | None = None
    starts_at: str | None = None
    ends_at: str | None = None
    publish: bool = True


class DuplicateIn(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=200)


class RescanRequestIn(BaseModel):
    question_id: int
    reason: str = Field(..., min_length=5, max_length=500)


class DecideIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=300)
    window_s: int | None = Field(None, ge=30, le=sess.WINDOW_MAX_S,
                                 description="Individual answer window (seconds) if the question has closed")


class GrantIn(BaseModel):
    assessment_id: int
    question_id: int
    intern_id: int
    window_s: int | None = Field(None, ge=30, le=sess.WINDOW_MAX_S)
    note: str | None = Field(None, max_length=300)


# --------------------------------------------------------------------------- sessions
def _label(a: Assessment) -> str:
    return f"Session {a.session_no}" + (f" · {a.session_label}" if a.session_label else "")


@router.post("/api/assessments/{aid}/run-again", status_code=201, summary="Run an assessment again as a new session")
def run_again(aid: int, body: RunAgainIn, request: Request, user: User = Depends(require_staff_trainer),
              db: Session = Depends(get_db)):
    src = ar._managed(db, aid, user)
    if src.status == "draft":
        raise HTTPException(409, "Publish this assessment before running it again - or simply edit the draft.")
    starts, ends = ar._times(body.starts_at, body.ends_at)
    if body.timers is not None and len(body.timers) != len(src.questions):
        raise HTTPException(422, f"Give one timer for each of the {len(src.questions)} questions.")
    audience = src.audience if body.audience is None else sess.audience_from(db, body.audience.model_dump(), user,
                                                                              src.audience)
    a = sess.copy_assessment(db, src, user, as_session=True, title=(body.title or "").strip() or None,
                             label=(body.label or "").strip() or None, audience=audience,
                             delivery=body.delivery or src.delivery, starts_at=starts, ends_at=ends, publish=body.publish)
    # Only the copy is changed: the earlier session keeps its own settings, timers, codes, answers and results.
    if body.description is not None:
        a.description = body.description.strip() or None
    if body.mode:
        a.mode = body.mode
    if body.exam_settings is not None:
        a.exam_settings = body.exam_settings.model_dump()
    if a.mode == "mobile":
        a.delivery = "self_paced"
        a.exam_settings = a.exam_settings or xs.ExamSettingsIn().model_dump()
    elif xs.trainer_paced(a):
        a.delivery = "live"
    for q, seconds in zip(a.questions, body.timers or []):
        q.time_limit_s = seconds
    if body.publish:
        ar.fix_participants(db, a, a.published_at)
        ar.advance(a, a.published_at)
        db.flush()
        ar.announce(db, a, a.published_at)
    audit(db, user, "assessment.session_created", f"Started {_label(a)} of “{a.title}” from session "
          f"{src.session_no} ({sess.audience_summary(a)})", entity_type="assessment", entity_id=a.id,
          details={"source_id": src.id, "series_id": a.series_id,
                   "changed": sorted(body.model_fields_set - {"publish"})}, request=request)
    commit_push(db)
    return ar.full_out(db, ar._get(db, a.id), request)


@router.post("/api/assessments/{aid}/duplicate", status_code=201, summary="Copy an assessment into a new editable draft")
def duplicate(aid: int, body: DuplicateIn, request: Request, user: User = Depends(require_staff_trainer),
              db: Session = Depends(get_db)):
    src = ar._managed(db, aid, user)
    a = sess.copy_assessment(db, src, user, as_session=False, title=(body.title or f"{src.title} (copy)")[:200])
    a.delivery = "live" if src.delivery == "live" else src.delivery
    audit(db, user, "assessment.duplicated", f"Duplicated “{src.title}” as “{a.title}”", entity_type="assessment",
          entity_id=a.id, details={"source_id": src.id}, request=request)
    db.commit()
    return ar.full_out(db, ar._get(db, a.id), request)


@router.get("/api/assessments/{aid}/sessions", summary="Every session (run) of this assessment with its results")
def sessions(aid: int, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = ar._managed(db, aid, user)
    items = sess.series_sessions(db, a)
    stats = ar._stats(db, [x.id for x in items])
    out = []
    for x in items:
        ar._sync(db, x)
        n, p, c = stats.get(x.id, (0, 0, 0))
        out.append({"id": x.id, "session_no": x.session_no, "session_label": x.session_label,
                    "state": ar.state_of(x), "delivery": x.delivery, "status": x.status,
                    "starts_at": iso_utc(x.starts_at), "ends_at": iso_utc(x.ends_at),
                    "published_at": iso_utc(x.published_at), "created_at": iso_utc(x.created_at),
                    "results_released": x.results_released, "audience_summary": sess.audience_summary(x),
                    "eligible": sess.participant_count(db, x), "participants": p, "submissions": n,
                    "accuracy": round(100 * c / n, 1) if n else None, "question_count": len(x.questions),
                    "can_manage": user.role == "admin" or x.created_by == user.id, "current": x.id == a.id})
    return {"series_id": sess.series_key(a), "title": a.title, "sessions": out}


@router.patch("/api/assessments/{aid}/audience", summary="Choose who may take this session")
def set_audience(aid: int, body: AudienceIn, request: Request, user: User = Depends(require_staff_trainer),
                 db: Session = Depends(get_db)):
    a = ar._managed(db, aid, user)
    if ar.state_of(a) == "ended":
        raise HTTPException(409, "This session has ended. Run it again to choose new participants.")
    a.audience = sess.audience_from(db, body.model_dump(), user, a.audience)
    if a.participants_frozen_at is not None:          # a deliberate change of the fixed list; nobody who started is removed
        ar.fix_participants(db, a, now_utc())
        if a.announced_at:
            ar.call_participants(db, a, again=True)
    audit(db, user, "assessment.audience", f"Participants of “{a.title}”: {sess.audience_summary(a)}",
          entity_type="assessment", entity_id=a.id, request=request)
    commit_push(db)
    return ar.full_out(db, a, request)


@router.post("/api/assessment-audience/preview", summary="Who a selection means: unique people, sources and conflicts")
def audience_preview(body: PreviewIn, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    previous = ar._managed(db, body.assessment_id, user).audience if body.assessment_id else None
    aud = sess.audience_from(db, body.model_dump(), user, previous)
    found = aud_svc.resolve(db, aud)
    removed = len(aud_svc.resolve(db, {**aud, "exclude": []})) - len(found) if aud and aud.get("exclude") else 0
    sources = Counter(w for why in found.values() for w in why)
    people = {r.id: r for r in db.execute(
        select(User.id, User.full_name, User.role, User.username, Employee.employee_code, InternProfile.intern_code)
        .outerjoin(Employee, Employee.user_id == User.id).outerjoin(InternProfile, InternProfile.user_id == User.id)
        .where(User.id.in_(list(found) or [-1])).order_by(User.full_name))}
    busy = {}
    for a in db.scalars(select(Assessment).where(Assessment.status == "published", Assessment.announced_at.is_not(None),
                                                 Assessment.id != (body.assessment_id or -1))):
        if ar.state_of(a) == "active" and a.exam_settings:
            done = set(db.scalars(select(AssessmentAttempt.user_id).where(
                AssessmentAttempt.assessment_id == a.id, AssessmentAttempt.status != "in_progress")))
            for uid in (sess.assigned_ids(db, a) & set(found)) - done:
                # another trainer's assessment is only shown as "another assessment"
                busy.setdefault(uid, a.title if user.role == "admin" or a.created_by == user.id else "another assessment")
    return {"count": len(found), "employees": sum(p.role == "employee" for p in people.values()),
            "interns": sum(p.role == "intern" for p in people.values()), "excluded": removed,
            "duplicates": sum(len(w) - 1 for w in found.values()),
            "summary": aud_svc.summary(aud) if aud and aud["mode"] == "custom" else None,
            "sources": [{"name": k, "count": v} for k, v in sorted(sources.items())],
            "people": [{"id": p.id, "full_name": p.full_name, "role": p.role, "via": found[p.id],
                        "code": p.employee_code or p.intern_code or p.username} for p in people.values()],
            "conflicts": [{"id": uid, "full_name": people[uid].full_name, "assessment": t} for uid, t in busy.items()]}


@router.get("/api/assessment-audience", summary="Classes, programmes and interns to choose participants from")
def audience_options(user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    rows = db.execute(select(User.id, User.full_name, User.username, InternProfile.intern_code,
                             InternProfile.batch, InternProfile.program)
                      .outerjoin(InternProfile, InternProfile.user_id == User.id)
                      .where(User.role == "intern", User.is_active.is_(True)).order_by(User.full_name)).all()
    staff = db.execute(select(User.id, User.full_name, User.username, Employee.employee_code, Employee.department)
                       .outerjoin(Employee, Employee.user_id == User.id)
                       .where(User.role == "employee", User.is_active.is_(True)).order_by(User.full_name)).all()
    batches, programs = {}, {}
    for r in rows:
        if r.batch:
            batches[r.batch] = batches.get(r.batch, 0) + 1
        if r.program:
            programs[r.program] = programs.get(r.program, 0) + 1
    return {"interns": [{"id": r.id, "full_name": r.full_name, "username": r.username, "intern_code": r.intern_code,
                          "batch": r.batch, "program": r.program} for r in rows],
            "employees": [{"id": r.id, "full_name": r.full_name, "username": r.username, "code": r.employee_code,
                           "department": r.department} for r in staff],
            "departments": [{"name": k, "count": v} for k, v in sorted(Counter(r.department for r in staff
                                                                               if r.department).items())],
            "batches": [{"name": k, "count": v} for k, v in sorted(batches.items())],
            "programs": [{"name": k, "count": v} for k, v in sorted(programs.items())],
            "groups": [{"id": g["id"], "name": g["name"], "count": g["active_members"], "trainer": g["trainer"]}
                       for g in groups.listing(db, user) if g["status"] == "active"]}


# --------------------------------------------------------------------------- rescans
def _codes(db: Session, user_ids: set[int]) -> dict[int, str]:
    if not user_ids:
        return {}
    return dict(db.execute(select(InternProfile.user_id, InternProfile.intern_code)
                           .where(InternProfile.user_id.in_(user_ids))).all())


def _out(db: Session, grants: list[RescanGrant]) -> list[dict]:
    at = now_utc()
    codes = _codes(db, {g.intern_id for g in grants})
    out = []
    for g in grants:
        d = sess.grant_out(g, at)
        d["intern"]["intern_code"] = codes.get(g.intern_id)
        out.append(d)
    return out


def _accepting(a: Assessment, q: Question, at) -> bool:
    return ar.state_of(a, at) == "active" and (a.delivery not in ar.TIMED_MODES or ar.question_phase(q, at) == "running")


def _expire_all(db: Session, grants: list[RescanGrant]) -> None:
    at = now_utc()
    changed = False
    for g in grants:
        if g.status in sess.OPEN:
            before = g.status
            sess.refresh(db, g, g.assessment, g.question, at, _accepting(g.assessment, g.question, at))
            changed |= g.status != before
    if changed:
        db.commit()


def _grants_query():
    return select(RescanGrant).options(selectinload(RescanGrant.intern), selectinload(RescanGrant.decider),
                                       selectinload(RescanGrant.question), selectinload(RescanGrant.assessment))


@router.get("/api/rescans", summary="Rescan requests and grants for assessments you manage (trainer/admin)")
def list_rescans(status: str | None = None, assessment_id: int | None = None,
                 user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    stmt = _grants_query().order_by(RescanGrant.requested_at.desc()).limit(300)
    if user.role != "admin":
        stmt = stmt.join(Assessment, Assessment.id == RescanGrant.assessment_id).where(Assessment.created_by == user.id)
    if assessment_id:
        stmt = stmt.where(RescanGrant.assessment_id == assessment_id)
    grants = list(db.scalars(stmt))
    _expire_all(db, grants)
    if status:
        grants = [g for g in grants if g.status == status]
    return _out(db, grants)


@router.get("/api/rescans/mine", summary="Your own rescan requests (intern)")
def my_rescans(assessment_id: int | None = None, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    stmt = _grants_query().where(RescanGrant.intern_id == user.id).order_by(RescanGrant.requested_at.desc())
    if assessment_id:
        stmt = stmt.where(RescanGrant.assessment_id == assessment_id)
    grants = list(db.scalars(stmt))
    _expire_all(db, grants)
    return _out(db, grants)


def _insert(db: Session, g: RescanGrant) -> RescanGrant:
    db.add(g)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, {"reason": "duplicate_request",
                                  "message": "A rescan request or permission for this answer is already open."})
    return g


@router.post("/api/rescans", status_code=201, summary="Ask your trainer to allow one rescan of an answer (intern)")
def request_rescan(body: RescanRequestIn, request: Request, user: User = Depends(require_participant),
                   db: Session = Depends(get_db)):
    q = db.get(Question, body.question_id)
    if not q:
        raise HTTPException(404, "Question not found.")
    a = ar._get(db, q.assessment_id)
    if a.status == "draft":
        raise HTTPException(404, "Question not found.")
    sess.assert_participant(db, a, user)
    if a.results_released:
        raise HTTPException(409, {"reason": "released", "message": "Results have been released, so answers can no "
                                  "longer be changed."})
    sub = db.scalar(select(Submission).where(Submission.intern_id == user.id, Submission.question_id == q.id))
    if not sub:
        raise HTTPException(409, {"reason": "not_answered", "message": f"You have not answered question "
                                  f"{q.position + 1}, so there is nothing to rescan."})
    existing = sess.find_open(db, user.id, q.id)
    if existing:
        at = now_utc()
        sess.refresh(db, existing, a, q, at, _accepting(a, q, at))
        if existing.status in sess.OPEN:
            raise HTTPException(409, {"reason": "duplicate_request", "message":
                                      "You already have a rescan request for this question "
                                      f"({existing.status})."})
        db.flush()
    g = RescanGrant(assessment_id=a.id, question_id=q.id, intern_id=user.id, status="pending", origin="intern",
                    reason=" ".join(body.reason.split()), requested_at=now_utc(), open_key=sess.open_key(user.id, q.id))
    sess.snapshot_original(g, sub)
    _insert(db, g)
    audit(db, user, "assessment.rescan_requested", f"Requested a rescan of Q{q.position + 1} in “{a.title}”",
          entity_type="assessment", entity_id=a.id, details={"grant_id": g.id}, request=request)
    db.commit()
    return _out(db, [g])[0]


def _managed_grant(db: Session, gid: int, user: User) -> RescanGrant:
    g = db.get(RescanGrant, gid)
    if not g:
        raise HTTPException(404, "Rescan request not found.")
    ar._can_manage(user, g.assessment)
    return g


@router.post("/api/rescans/{gid}/decide", summary="Approve or reject an intern's rescan request (trainer/admin)")
def decide(gid: int, body: DecideIn, request: Request, user: User = Depends(require_staff_trainer),
           db: Session = Depends(get_db)):
    g = _managed_grant(db, gid, user)
    a, q = g.assessment, g.question
    at = now_utc()
    sess.refresh(db, g, a, q, at, _accepting(a, q, at))
    if g.status != "pending":
        db.commit()
        raise HTTPException(409, {"reason": "not_pending", "message": f"This request is already {g.status}."})
    if body.approve and a.results_released:
        raise HTTPException(409, {"reason": "released", "message": "Results have been released - hide them first "
                                  "if this answer really must change."})
    g.decided_by, g.decided_at, g.decision_note = user.id, at, (body.note or "").strip() or None
    if body.approve:
        g.status = "approved"
        g.window_until = sess.window_for(q, a, at, body.window_s, _accepting(a, q, at))
    else:
        g.status, g.open_key = "rejected", None
    audit(db, user, "assessment.rescan_" + ("approved" if body.approve else "rejected"),
          f"{'Approved' if body.approve else 'Rejected'} rescan of Q{q.position + 1} for {g.intern.full_name} in "
          f"“{a.title}”", entity_type="assessment", entity_id=a.id, details={"grant_id": g.id}, request=request)
    db.commit()
    return _out(db, [g])[0]


@router.post("/api/rescans/grant", status_code=201, summary="Give one participant permission to rescan one question")
def grant(body: GrantIn, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = ar._managed(db, body.assessment_id, user)
    q = ar._question(a, body.question_id)
    intern = db.get(User, body.intern_id)
    if not intern or intern.role not in sess.PARTICIPANT_ROLES or not intern.is_active:
        raise HTTPException(404, "Participant not found.")
    if a.status == "draft":
        raise HTTPException(409, "Publish the assessment first.")
    if a.results_released:
        raise HTTPException(409, {"reason": "released", "message": "Results have been released - hide them first "
                                  "if this answer really must change."})
    sess.assert_participant(db, a, intern)
    at = now_utc()
    existing = sess.find_open(db, intern.id, q.id)
    if existing:
        sess.refresh(db, existing, a, q, at, _accepting(a, q, at))
        if existing.status == "pending":          # a direct grant answers the intern's own request
            existing.status, existing.decided_by, existing.decided_at = "approved", user.id, at
            existing.decision_note = (body.note or "").strip() or None
            existing.window_until = sess.window_for(q, a, at, body.window_s, _accepting(a, q, at))
            db.commit()
            return _out(db, [existing])[0]
        if existing.status == "approved":
            raise HTTPException(409, {"reason": "duplicate_request", "message": "This intern already has an unused "
                                      "rescan permission for this question."})
        db.flush()
    sub = db.scalar(select(Submission).where(Submission.intern_id == intern.id, Submission.question_id == q.id))
    g = RescanGrant(assessment_id=a.id, question_id=q.id, intern_id=intern.id, status="approved", origin="staff",
                    reason=None, requested_at=at, decided_by=user.id, decided_at=at,
                    decision_note=(body.note or "").strip() or None, open_key=sess.open_key(intern.id, q.id),
                    window_until=sess.window_for(q, a, at, body.window_s, _accepting(a, q, at)))
    sess.snapshot_original(g, sub)
    _insert(db, g)
    audit(db, user, "assessment.rescan_granted", f"Allowed {intern.full_name} one rescan of Q{q.position + 1} in "
          f"“{a.title}”", entity_type="assessment", entity_id=a.id, details={"grant_id": g.id}, request=request)
    db.commit()
    return _out(db, [g])[0]


@router.post("/api/rescans/{gid}/cancel", summary="Withdraw a pending request (intern) or an unused permission (staff)")
def cancel(gid: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    g = db.get(RescanGrant, gid)
    if not g:
        raise HTTPException(404, "Rescan request not found.")
    if user.role == "intern":
        if g.intern_id != user.id or g.status != "pending":
            raise HTTPException(409, "Only your own pending requests can be withdrawn.")
    else:
        if user.role not in ("admin", "trainer"):
            raise HTTPException(403, "Not allowed.")
        ar._can_manage(user, g.assessment)
        if g.status not in sess.OPEN:
            raise HTTPException(409, f"This permission is already {g.status}.")
    g.status, g.open_key = "cancelled", None
    audit(db, user, "assessment.rescan_cancelled", f"Cancelled rescan #{g.id} in “{g.assessment.title}”",
          entity_type="assessment", entity_id=g.assessment_id, request=request)
    db.commit()
    return _out(db, [g])[0]


@router.get("/api/rescans/summary", summary="Count of pending rescan requests (trainer/admin badge)")
def rescan_summary(user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    stmt = select(func.count(RescanGrant.id)).where(RescanGrant.status == "pending")
    if user.role != "admin":
        stmt = stmt.join(Assessment, Assessment.id == RescanGrant.assessment_id).where(Assessment.created_by == user.id)
    return {"pending": db.scalar(stmt) or 0}
