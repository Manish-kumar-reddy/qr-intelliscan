"""Reusable assessment sessions, participant lists and authorised rescans.

A *session* is one run of an assessment. "Run again" copies the questions and options of an earlier session into a
new assessment row in the same series, so each run has its own:
- QR tokens: codes from an earlier run never reach a new one;
- question timers, participants, answers, rescan permissions and scores;
- result release.

Old sessions are never edited, so their results keep the exact questions that were asked.

A *rescan grant* lets exactly one intern replace (or, if they missed it, make) exactly one answer in one session.
The rules are enforced here and in the database: the UNIQUE open_key allows only one open grant, and the grant is
consumed by an UPDATE conditioned on status='approved'.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from ..models import AnswerOption, Assessment, AssessmentParticipant, Question, RescanGrant, Submission, User
from ..utils import iso_utc, now_utc
from . import audience as aud_svc

# "all" (stored as NULL) = every active intern. The other modes can include employees.
AUDIENCE_MODES = ("all", "batches", "programs", "interns", "everyone", "employees", "departments", "people", "custom")
PARTICIPANT_ROLES = ("intern", "employee")
WINDOW_DEFAULT_S = 120
WINDOW_MAX_S = 3600


# --------------------------------------------------------------------------- participants
def normalise_audience(mode: str, values: list) -> dict | None:
    if mode == "all":
        return None
    if mode not in AUDIENCE_MODES:
        raise HTTPException(422, "Unknown participant selection.")
    if mode in ("everyone", "employees"):
        return {"mode": mode, "values": []}
    if mode in ("interns", "people"):
        clean = sorted({int(v) for v in values if str(v).strip().lstrip("-").isdigit()})
    else:
        clean = sorted({" ".join(str(v).split()) for v in values if str(v).strip()})
    if not clean:
        raise HTTPException(422, "Choose at least one participant, class or programme - or select all interns.")
    return {"mode": mode, "values": clean}


def audience_from(db: Session, body: dict, user: User, previous: dict | None = None) -> dict | None:
    """Validated audience to store, from any accepted request format."""
    mode = str(body.get("mode") or "all")
    if mode != "custom":
        return normalise_audience(mode, body.get("values") or [])
    try:
        custom = aud_svc.CustomAudience.model_validate({k: v for k, v in body.items() if v is not None})
    except ValidationError:
        raise HTTPException(422, "Invalid participant selection.") from None
    return aud_svc.normalise_custom(db, custom, user, previous)


def participant_ids(db: Session, a: Assessment) -> set[int] | None:
    """Active user ids allowed to take this session, or None when every active intern may (unpublished or older
    assessments without a selection). A published assessment uses its fixed list."""
    if a.participants_frozen_at is not None:
        return set(db.scalars(select(User.id).join(AssessmentParticipant, AssessmentParticipant.user_id == User.id)
                              .where(AssessmentParticipant.assessment_id == a.id, User.is_active.is_(True))))
    aud = a.audience or None
    if not aud or aud.get("mode") in (None, "all"):
        return None
    return set(aud_svc.resolve(db, aud))


def participant_count(db: Session, a: Assessment) -> int:
    ids = participant_ids(db, a)
    if ids is not None:
        return len(ids)
    return db.scalar(select(func.count(User.id)).where(User.role == "intern", User.is_active.is_(True))) or 0


def assigned_ids(db: Session, a: Assessment) -> set[int]:
    ids = participant_ids(db, a)
    if ids is None:
        ids = set(db.scalars(select(User.id).where(User.role == "intern", User.is_active.is_(True))))
    return ids


def correct_case():
    return case((Submission.is_correct.is_(True), 1), else_=0)


def is_participant(db: Session, a: Assessment, user: User) -> bool:
    if a.participants_frozen_at is not None:
        return user.role in PARTICIPANT_ROLES and aud_svc.row(db, a.id, user.id) is not None
    ids = participant_ids(db, a)
    return user.role == "intern" if ids is None else user.id in ids


def assert_participant(db: Session, a: Assessment, user: User) -> None:
    if not is_participant(db, a, user):
        raise HTTPException(403, {"reason": "not_participant",
                                  "message": f"You are not a participant of “{a.title}”"
                                             f"{' (' + a.session_label + ')' if a.session_label else ''}. "
                                             "Ask your trainer to add you to this session."})


def audience_summary(a: Assessment) -> str:
    aud = a.audience or None
    if not aud:
        return "All interns"
    if aud["mode"] == "custom":
        return aud_svc.summary(aud)
    n = len(aud.get("values") or [])
    if aud["mode"] == "interns":
        return f"{n} selected intern{'s' if n != 1 else ''}"
    if aud["mode"] == "everyone":
        return "All employees and interns"
    if aud["mode"] == "employees":
        return "All employees"
    if aud["mode"] == "people":
        return f"{n} selected {'people' if n != 1 else 'person'}"
    if aud["mode"] == "departments":
        vals = aud.get("values") or []
        return f"Department{'s' if n != 1 else ''}: " + ", ".join(vals[:3]) + (f" +{n - 3} more" if n > 3 else "")
    label = "Class" if aud["mode"] == "batches" else "Programme"
    vals = aud.get("values") or []
    return f"{label}{'es' if aud['mode'] == 'batches' and n != 1 else 's' if n != 1 else ''}: " + ", ".join(vals[:3]) + \
        (f" +{n - 3} more" if n > 3 else "")


# --------------------------------------------------------------------------- sessions
def series_key(a: Assessment) -> int:
    return a.series_id or a.id


def series_sessions(db: Session, a: Assessment) -> list[Assessment]:
    key = series_key(a)
    return list(db.scalars(select(Assessment).where((Assessment.series_id == key) | (Assessment.id == key))
                           .order_by(Assessment.session_no, Assessment.id)))


def copy_assessment(db: Session, src: Assessment, user: User, *, as_session: bool, title: str | None = None,
                    label: str | None = None, audience: dict | None = None, delivery: str | None = None,
                    starts_at: datetime | None = None, ends_at: datetime | None = None,
                    publish: bool = False) -> Assessment:
    """New assessment with copies of src's questions and options (fresh QR tokens, timers not started).

    as_session=True: the next session of the same series (Run again). Otherwise a new, independent draft that can be
    edited freely (Duplicate)."""
    a = Assessment(title=title or src.title, description=src.description, topic=src.topic,
                   difficulty=src.difficulty, creation_mode=src.creation_mode,
                   delivery=delivery or src.delivery, created_by=user.id, starts_at=starts_at, ends_at=ends_at,
                   session_label=label, audience=audience, mode=src.mode or "qr",
                   exam_settings=src.exam_settings)
    if as_session:
        key = series_key(src)
        if src.series_id is None:
            src.series_id = key                      # the first run joins its own series explicitly
        a.series_id = key
        a.session_no = (db.scalar(select(func.max(Assessment.session_no)).where(
            (Assessment.series_id == key) | (Assessment.id == key))) or 1) + 1
    for q in src.questions:
        nq = Question(position=q.position, text=q.text, explanation=q.explanation, source=q.source,
                      time_limit_s=q.time_limit_s, answer_check=q.answer_check)
        nq.options = [AnswerOption(position=o.position, text=o.text, is_correct=o.is_correct) for o in q.options]
        a.questions.append(nq)
    if publish:
        a.status, a.published_at = "published", now_utc()
    db.add(a)
    db.flush()
    return a


# --------------------------------------------------------------------------- rescans
OPEN = ("pending", "approved")


def open_key(intern_id: int, question_id: int) -> str:
    return f"{intern_id}:{question_id}"


def grant_window_valid(g: RescanGrant, a: Assessment, q: Question, at: datetime, accepting: bool) -> bool:
    """Whether an approved grant can be used right now.
    accepting: the question itself is open for everyone at this instant."""
    if g.status != "approved" or a.results_released:
        return False
    if g.window_until is not None:
        return at <= g.window_until
    return accepting


def refresh(db: Session, g: RescanGrant, a: Assessment, q: Question, at: datetime, accepting: bool) -> RescanGrant:
    """Persist lazy expiry: an approved grant whose window passed, or any open grant once results are released."""
    expired = (g.status == "approved" and not grant_window_valid(g, a, q, at, accepting)) or \
              (g.status == "pending" and a.results_released)
    if expired:
        g.status, g.open_key = "expired", None
    return g


def find_open(db: Session, intern_id: int, question_id: int) -> RescanGrant | None:
    return db.scalar(select(RescanGrant).where(RescanGrant.open_key == open_key(intern_id, question_id)))


def consume(db: Session, g: RescanGrant, option: AnswerOption, at: datetime) -> bool:
    """Atomically mark the grant used. False if another request used (or staff withdrew) it first."""
    res = db.execute(update(RescanGrant).where(RescanGrant.id == g.id, RescanGrant.status == "approved")
                     .values(status="used", used_at=at, open_key=None, replacement_option_id=option.id,
                             replacement_letter=option.letter, replacement_text=option.text[:500])
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    db.expire(g)
    return True


def snapshot_original(g: RescanGrant, sub: Submission | None) -> None:
    if sub is not None:
        g.original_option_id, g.original_letter = sub.option_id, sub.option.letter
        g.original_text, g.original_submitted_at = sub.option.text[:500], sub.submitted_at


def window_for(q: Question, a: Assessment, at: datetime, seconds: int | None, accepting: bool) -> datetime | None:
    """None while the question is still open for everyone (the grant lasts as long as the question); otherwise an
    individual window of `seconds` (default 2 minutes) for this one intern."""
    if accepting and seconds is None:
        return None
    return at + timedelta(seconds=max(30, min(WINDOW_MAX_S, seconds or WINDOW_DEFAULT_S)))


def grant_out(g: RescanGrant, at: datetime | None = None) -> dict:
    at = at or now_utc()
    q, a = g.question, g.assessment
    return {
        "id": g.id, "status": g.status, "origin": g.origin, "reason": g.reason,
        "requested_at": iso_utc(g.requested_at), "decided_at": iso_utc(g.decided_at),
        "decided_by": g.decider.full_name if g.decider else None, "decision_note": g.decision_note,
        "window_until": iso_utc(g.window_until),
        "window_remaining_s": max(0, math.ceil((g.window_until - at).total_seconds())) if g.window_until else None,
        "assessment": {"id": a.id, "title": a.title, "session_no": a.session_no, "session_label": a.session_label,
                       "results_released": a.results_released},
        "question": {"id": q.id, "number": q.position + 1, "text": q.text},
        "intern": {"id": g.intern.id, "full_name": g.intern.full_name, "username": g.intern.username},
        "original": {"letter": g.original_letter, "text": g.original_text,
                     "submitted_at": iso_utc(g.original_submitted_at)} if g.original_letter else None,
        "replacement": {"letter": g.replacement_letter, "text": g.replacement_text,
                        "submitted_at": iso_utc(g.used_at)} if g.replacement_letter else None,
    }
