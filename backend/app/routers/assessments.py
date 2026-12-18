from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, delete as sql_delete, func, select, update as sql_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..database import SessionLocal, get_db
from ..models import AnswerOption, Assessment, AssessmentAttempt, Question, QuestionScan, RescanGrant, Submission, User
from ..security import get_current_user, require_roles, require_staff_trainer
from ..services import assessment_sessions as sess
from ..services import audience as aud_svc
from ..services import attempts as att_svc
from ..services import distractors as dx
from ..services import exam_settings as xs
from ..services import question_codes as codes
from ..services import question_gen as qgen
from ..services.ai import AIError, ai_status, generate_structured
from ..services.distractors import answer_key
from ..services.realtime import after_commit, hub
from ..services.realtime import commit as commit_push
from ..utils import audit, extract_token, iso_ms, iso_utc, now_utc, parse_to_utc, qr_kind, qr_url, to_local

router = APIRouter(prefix="/api/assessments", tags=["Assessments"])
log = logging.getLogger("qr_intelliscan.assessments")
require_participant = require_roles(*sess.PARTICIPANT_ROLES)


# --------------------------------------------------------------------------- schemas
def _not_blank(v: str) -> str:
    v = " ".join(str(v).split())
    if not v:
        raise ValueError("must not be blank")
    return v


class OptionIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    is_correct: bool = False


class QuestionIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    explanation: str | None = Field(None, max_length=2000)
    source: Literal["manual", "ai_assisted", "ai_generated", "pdf_generated", "pdf_import"] = "manual"
    options: list[OptionIn] = Field(..., min_length=2, max_length=10)
    time_limit_s: int = Field(30, ge=1, le=5999, description="Live countdown in seconds (any value 1-5999)")
    answer_check: Literal["key", "ai_unverified", "missing", "verified"] | None = None

    @model_validator(mode="after")
    def _check(self):
        marked = sum(o.is_correct for o in self.options)
        # An imported question without a known answer may be saved in a draft, but never published.
        if marked != 1 and not (marked == 0 and self.answer_check == "missing"):
            raise ValueError("Each question must have exactly one correct option.")
        if not self.text.strip() or any(not o.text.strip() for o in self.options):
            raise ValueError("Question text and answer options must not be blank.")
        texts = [answer_key(o.text) for o in self.options]
        if len(set(texts)) != len(texts):
            raise ValueError("Answer options within a question must be unique.")
        return self


class AssessmentIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    description: str | None = Field(None, max_length=2000)
    topic: str | None = Field(None, max_length=160)
    difficulty: Literal["easy", "medium", "hard", "mixed"] | None = None
    creation_mode: Literal["manual", "ai_assisted", "ai_generated", "pdf"] = "manual"
    mode: Literal["qr", "mobile"] | None = None            # omitted = QR (create) / unchanged (update)
    exam_settings: xs.ExamSettingsIn | None = None
    audience: dict | None = None                           # {"mode": ..., "values": [...]}; omitted = unchanged
    delivery: Literal["self_paced", "live", "timed"] = "self_paced"
    starts_at: str | None = None
    ends_at: str | None = None
    questions: list[QuestionIn] = Field(default_factory=list, max_length=100)


class ScheduleIn(BaseModel):
    starts_at: str | None = None
    ends_at: str | None = None


class ScanIn(BaseModel):
    qr_payload: str = Field(..., min_length=4, max_length=500)
    channel: Literal["camera", "link", "scanner", "upload"] = "camera"


class DistractorIn(BaseModel):
    # Short questions ("2+3") and single-character answers ("5", "x", "B") are valid.
    question: str = Field(..., min_length=1, max_length=2000)
    correct_answer: str = Field(..., min_length=1, max_length=500)
    num_options: int = Field(4, ge=2, le=10)
    difficulty: Literal["easy", "medium", "hard"] = "medium"

    @field_validator("question", "correct_answer")
    @classmethod
    def _clean(cls, v):
        return _not_blank(v)


class GenerateIn(BaseModel):
    topic: str = Field(..., min_length=2, max_length=200)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    num_questions: int = Field(5, ge=1, le=30)
    num_options: int = Field(4, ge=2, le=10)
    # Questions already in the draft ("Generate remaining"): never generated again, never duplicated.
    avoid: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("avoid")
    @classmethod
    def _avoid(cls, v):
        return [str(x)[:500] for x in v if str(x).strip()]

    def spec(self) -> qgen.Spec:
        return qgen.Spec(self.topic.strip(), self.difficulty, self.num_questions, self.num_options, self.avoid)


class AIDistractors(BaseModel):
    distractors: list[str] = Field(..., min_length=1, max_length=16)

    @field_validator("distractors")
    @classmethod
    def _clean(cls, v):
        return [str(x).strip() for x in v]


# --------------------------------------------------------------------------- helpers
def state_of(a: Assessment, at: datetime | None = None) -> str:
    """draft | scheduled | active | ended"""
    at = at or now_utc()
    if a.status == "draft":
        return "draft"
    if a.status == "closed" or (a.ends_at and at >= a.ends_at):
        return "ended"
    if a.starts_at and at < a.starts_at:
        return "scheduled"
    return "active"


def _get(db: Session, aid: int) -> Assessment:
    # Questions and their options are used by almost every assessment endpoint: load them in two queries instead
    # of one per question.
    a = db.get(Assessment, aid, options=[selectinload(Assessment.questions).selectinload(Question.options)])
    if not a:
        raise HTTPException(404, "Assessment not found.")
    _sync(db, a)
    return a


def _can_manage(user: User, a: Assessment) -> None:
    if user.role != "admin" and a.created_by != user.id:
        raise HTTPException(403, "You can only manage assessments you created.")


def _times(starts: str | None, ends: str | None) -> tuple[datetime | None, datetime | None]:
    try:
        s = parse_to_utc(starts) if starts else None
        e = parse_to_utc(ends) if ends else None
    except ValueError:
        raise HTTPException(422, "Invalid start or end time.")
    if s and e and e <= s:
        raise HTTPException(422, "End time must be after the start time.")
    return s, e


# --------------------------------------------------------------------------- live countdown helpers
MAX_DURATION_S = 5999  # 99:59 — the trainer may pick any whole number of seconds from 1 up to this


def question_phase(q: Question, at: datetime | None = None) -> str:
    """pending (never started) | running (countdown active) | ended (countdown reached 00:00 or stopped).
    "Scan first, reveal later" adds scanning: people scan the code, the question is hidden and no time runs."""
    if not q.opened_at or not q.closes_at:
        return "scanning" if q.scan_opened_at else "pending"
    return "running" if (at or now_utc()) < q.closes_at else "ended"


def timing_out(q: Question, at: datetime | None = None) -> dict:
    at = at or now_utc()
    phase = question_phase(q, at)
    return {"phase": phase, "opened_at": iso_ms(q.opened_at), "closes_at": iso_ms(q.closes_at),
            "remaining_ms": max(0, int((q.closes_at - at).total_seconds() * 1000)) if phase == "running" else 0}


def _running_question(a: Assessment, at: datetime) -> Question | None:
    return next((q for q in a.questions if question_phase(q, at) == "running"), None)


def _scanning_question(a: Assessment, at: datetime) -> Question | None:
    return next((q for q in a.questions if question_phase(q, at) == "scanning"), None) if xs.waits(a) else None


def ready_ids(db: Session, q: Question) -> set[int]:
    """Who scanned this question in time."""
    return set(db.scalars(select(QuestionScan.user_id).where(QuestionScan.question_id == q.id)))


TIMED_MODES = ("live", "timed")   # live: the trainer starts each question; timed: automatic progression


def timed_start(a: Assessment) -> datetime | None:
    """When an automatic (timed) assessment begins: its scheduled start, but never before it was published."""
    marks = [t for t in (a.starts_at, a.published_at) if t]
    return max(marks) if marks else None


def advance(a: Assessment, at: datetime) -> bool:
    """Automatic progression for `timed` delivery, driven purely by server timestamps.

    Question 1 opens at the assessment's start; every following question opens at the exact instant the previous
    one closed; when the last one closes the assessment closes. Because each opening time is chained from stored
    timestamps (never from "now"), the result is identical whether this runs every second (background ticker), on
    the next request, or after the server was idle - closing the browser cannot pause or reset anything.
    Returns True if anything changed. Idempotent, so concurrent callers converge on the same values.
    """
    if a.status != "published":
        return False
    if a.delivery == "live":
        return _close_finished_live(a, at)
    if a.delivery != "timed":
        return False
    start = timed_start(a)
    if start is None or at < start or not a.questions:
        return False
    changed = False
    prev_close: datetime | None = None
    for q in sorted(a.questions, key=lambda x: x.position):
        if q.opened_at is None:
            open_at = prev_close or start
            if a.ends_at and open_at >= a.ends_at:
                break
            q.opened_at = open_at
            q.closes_at = open_at + timedelta(seconds=q.time_limit_s)
            if a.ends_at and q.closes_at > a.ends_at:   # never run past the assessment's end time
                q.closes_at = a.ends_at
            changed = True
        if q.closes_at and q.closes_at > at:
            return changed                               # this question is running now
        prev_close = q.closes_at
    # Every question has finished (or the end time was reached): close the whole assessment.
    last = max((q.closes_at for q in a.questions if q.closes_at), default=at)
    a.status = "closed"
    if not a.ends_at or a.ends_at > last:
        a.ends_at = last
    log.info("Timed assessment %s closed automatically at %s", a.id, last)
    return True


def _close_finished_live(a: Assessment, at: datetime) -> bool:
    """A trainer-paced session is complete once every question has run and its countdown has ended: close it, so it
    never stays "Live" with nothing left to run (it can then be run again as a new session)."""
    if not a.questions or any(q.closes_at is None or q.closes_at > at for q in a.questions):
        return False
    last = max(q.closes_at for q in a.questions)
    a.status = "closed"
    if not a.ends_at or a.ends_at > last:
        a.ends_at = last
    log.info("Live assessment %s closed: all %d questions have ended", a.id, len(a.questions))
    return True


def _sync(db: Session, a: Assessment, at: datetime | None = None) -> None:
    if advance(a, at or now_utc()):
        tell_question(db, a)
        commit_push(db)


# --------------------------------------------------------------------------- telling participants it has started
def has_begun(a: Assessment, at: datetime) -> bool:
    """A trainer-paced session begins with its first question; every other kind as soon as it is open. A projector
    assessment without codes opens at once, so people can join (and agree to the camera) before question 1."""
    return state_of(a, at) == "active" and (a.delivery != "live" or xs.no_qr(a) or any(q.opened_at or q.scan_opened_at for q in a.questions))


def path_of(a: Assessment) -> str:
    return f"/assessments/{a.id}/exam" if a.mode == "mobile" else f"/scan?assessment={a.id}"


def active_out(a: Assessment, state: dict | None = None) -> dict:
    """state: att_svc.lock_state() of the person this is for (left out of messages sent to everybody)."""
    mode = a.mode or "qr"
    return {"id": a.id, "title": a.title, "mode": mode, "session_label": a.session_label,
            "path": path_of(a), "scanner": xs.scanner(a), "presentation": xs.of(a)["presentation"],
            "qr_format": "single" if xs.single(a) else "multiple", **(state or {}),
            "auto_open": xs.of(a)["auto_open"], "started_at": iso_utc(a.announced_at),
            "created_by": a.creator.full_name if a.creator else None}


def call_participants(db: Session, a: Assessment, *, again: bool = False) -> int:
    """Push "assessment started" to the assigned people who are signed in and have not finished."""
    done = set(db.scalars(select(AssessmentAttempt.user_id).where(AssessmentAttempt.assessment_id == a.id,
                                                                  AssessmentAttempt.status != "in_progress")))
    ids = sess.assigned_ids(db, a) - done
    msg = {"type": "assessment_started", "again": again, "assessment": active_out(a)}
    after_commit(db, lambda: hub.to_users(ids, msg))
    return len(ids & hub.online())


def tell_question(db: Session, a: Assessment) -> None:
    """The running question changed. Only hints to ask again: the projector and the trainer's screens always, and with
    one code per question also the phones, which open or close their scanner with it."""
    after_commit(db, lambda i=a.id: hub.stage_changed(i))
    if xs.single(a):
        ids, aid = sess.assigned_ids(db, a), a.id
        after_commit(db, lambda: hub.to_users(ids, {"type": "question", "assessment_id": aid}))


def announce(db: Session, a: Assessment, at: datetime) -> bool:
    """Announce a start exactly once. Assessments without exam settings (created earlier) are never announced."""
    if a.announced_at is not None or not a.exam_settings or not has_begun(a, at):
        return False
    a.announced_at = at
    call_participants(db, a)
    return True


_NEXT_DUE: dict[str, datetime | None] = {"at": None}


def advance_due(db: Session, at: datetime | None = None) -> int:
    """Background ticker body: advance every running timed assessment. Returns how many changed.
    Also notes the next instant something is due (a start or a question closing) for the ticker's sleep."""
    at = at or now_utc()
    changed = att_svc.expire_due(db, at)
    soonest: datetime | None = att_svc.next_deadline(db)
    for a in db.scalars(select(Assessment).options(selectinload(Assessment.questions))
                        .where(Assessment.status == "published", Assessment.announced_at.is_(None),
                               Assessment.delivery != "live")):
        if a.exam_settings:
            changed += announce(db, a, at)
            if a.starts_at and a.starts_at > at and (soonest is None or a.starts_at < soonest):
                soonest = a.starts_at
    for a in db.scalars(select(Assessment).options(selectinload(Assessment.questions))
                        .where(Assessment.delivery.in_(TIMED_MODES), Assessment.status == "published")):
        if advance(a, at):
            changed += 1
            tell_question(db, a)
        if a.status != "published":
            continue
        start = timed_start(a) if a.delivery == "timed" else None
        due = start if start and start > at else min((q.closes_at for q in a.questions
                                                      if q.closes_at and q.closes_at > at), default=None)
        if due and (soonest is None or due < soonest):
            soonest = due
    if changed:
        commit_push(db)
    _NEXT_DUE["at"] = soonest
    return changed


def seconds_until_next_due(now: datetime | None = None) -> float:
    due = _NEXT_DUE["at"]
    if due is None:
        return 15.0
    return max(1.0, min(15.0, (due - (now or now_utc())).total_seconds()))


def _assert_question_accepting(a: Assessment, q: Question, at: datetime) -> None:
    """Timed and live assessments accept an answer only while that question's server-side countdown is running.
    This is the single gate for every submission path: in-app camera, phone-camera deep links, printed sheets,
    the Present view, image upload and keyboard-wedge scanners all submit through /scan."""
    if a.delivery not in TIMED_MODES:
        return
    phase = question_phase(q, at)
    if phase == "scanning":
        raise HTTPException(409, {"reason": "not_revealed", "message": f"Question {q.position + 1} has not been shown "
                                  "yet. Answers open when your trainer reveals it."})
    if phase == "pending":
        msg = (f"Question {q.position + 1} has not opened yet - it opens automatically when the previous question's "
               "timer ends." if a.delivery == "timed" else
               f"Question {q.position + 1} has not started yet. Wait for your trainer to start it.")
        raise HTTPException(409, {"reason": "not_started", "message": msg})
    if phase == "ended":
        raise HTTPException(409, {"reason": "time_up", "message":
                                  f"Time is up for question {q.position + 1}. Answers closed at "
                                  f"{to_local(q.closes_at):%I:%M:%S %p}."})


def _stats(db: Session, ids: list[int]) -> dict[int, tuple[int, int, int]]:
    """{assessment id: (submissions, distinct interns, correct)} for many assessments in one query."""
    if not ids:
        return {}
    return {aid: (n, p, int(c or 0)) for aid, n, p, c in db.execute(
        select(Submission.assessment_id, func.count(Submission.id), func.count(func.distinct(Submission.intern_id)),
               func.sum(case((Submission.is_correct.is_(True), 1), else_=0)))
        .where(Submission.assessment_id.in_(ids)).group_by(Submission.assessment_id))}


def actions_for(a: Assessment, at: datetime | None = None) -> list[str]:
    """What a trainer can do with this session right now - the single source for the buttons on every screen."""
    at = at or now_utc()
    st = state_of(a, at)
    started = [q for q in a.questions if q.opened_at or q.scan_opened_at]
    acts: list[str] = []
    if a.status == "draft":
        acts += ["edit", "publish"]
    elif st in ("scheduled", "active"):
        if a.mode == "mobile":
            acts.append("monitor")
        elif a.delivery == "timed":
            acts.append("open_live")
        elif not started:
            acts.append("run_live")
        else:
            acts.append("resume_live")
        acts.append("close")
    else:
        acts.append("run_again")
    if a.status != "draft":
        acts += ["results", "sessions"] + (["monitor"] if a.exam_settings and "monitor" not in acts else [])
    acts.append("duplicate")
    return acts


def live_progress(a: Assessment, at: datetime | None = None) -> dict:
    at = at or now_utc()
    return {"total": len(a.questions), "started": sum(1 for q in a.questions if q.opened_at or q.scan_opened_at),
            "ended": sum(1 for q in a.questions if question_phase(q, at) == "ended"),
            "running": next((q.position + 1 for q in a.questions if question_phase(q, at) in ("running", "scanning")), None)}


def summary_out(db: Session, a: Assessment, stats: tuple[int, int, int] | None = None,
                session_count: int | None = None) -> dict:
    if stats is None:
        stats = _stats(db, [a.id]).get(a.id, (0, 0, 0))
    if session_count is None:
        key = sess.series_key(a)
        session_count = db.scalar(select(func.count(Assessment.id)).where(
            (Assessment.series_id == key) | (Assessment.id == key))) or 1
    subs, interns, correct = stats
    at = now_utc()
    return {
        "mode": a.mode or "qr", "exam_settings": xs.of(a), "monitored": xs.of(a)["security"]["mode"] != "off",
        "series_id": sess.series_key(a), "session_no": a.session_no or 1, "session_label": a.session_label,
        "session_count": session_count, "audience": a.audience, "audience_summary": sess.audience_summary(a),
        "actions": actions_for(a, at), "live_progress": live_progress(a, at),
        "id": a.id, "title": a.title, "description": a.description, "topic": a.topic, "difficulty": a.difficulty,
        "creation_mode": a.creation_mode, "status": a.status, "state": state_of(a), "delivery": a.delivery,
        "starts_at": iso_utc(a.starts_at), "ends_at": iso_utc(a.ends_at), "results_released": a.results_released,
        "question_count": len(a.questions), "submission_count": subs, "participant_count": interns,
        "accuracy": round(100 * correct / subs, 1) if subs else None,
        "created_by": a.creator.full_name if a.creator else None, "created_at": iso_utc(a.created_at),
        "published_at": iso_utc(a.published_at),
    }


def option_code(a: Assessment, o: AnswerOption, request: Request | None) -> dict:
    """The answer's own QR code. With one code per question there is none (and a scanned one would be refused)."""
    if xs.single(a):
        return {"qr_token": None, "qr_url": None, "qr_image": None}
    return {"qr_token": o.qr_token, "qr_url": qr_url("a", o.qr_token, request),
            "qr_image": f"/api/public/qr/a/{o.qr_token}.png"}


def question_run(a: Assessment, q: Question, at: datetime) -> tuple[datetime | None, bool]:
    """(when this question was started, whether it is over). Only stored times: nothing that changes while it is open.
    "Scan first": the code lives only while people scan. Revealing the question ends it for good."""
    state = state_of(a, at)
    if xs.waits(a) and q.scan_opened_at:
        return q.scan_opened_at, state == "ended" or q.opened_at is not None
    if a.delivery in TIMED_MODES:
        return q.opened_at, state == "ended" or question_phase(q, at) == "ended"
    return (a.published_at if state in ("active", "ended") else None), state == "ended"


def question_code(a: Assessment, q: Question, request: Request | None, at: datetime) -> dict | None:
    """The one code of a question: none before it starts, the same until it ends, then only the one for rescans."""
    started, over = question_run(a, q, at)
    if not xs.single(a) or xs.no_qr(a) or a.status == "draft" or started is None:
        return None
    if xs.scan_first(a) and over and _accepting(a, q, at):
        return None                              # the question is on the screen: there is no code beside it
    token = codes.code_for(q.id, started, over)
    return {"url": qr_url("q", token, request), "image": f"/api/public/qr/q/{token}.png"}


def full_out(db: Session, a: Assessment, request: Request) -> dict:
    out = summary_out(db, a)
    out["questions"] = [{
        "id": q.id, "position": q.position, "text": q.text, "explanation": q.explanation, "source": q.source,
        "answer_check": q.answer_check, "time_limit_s": q.time_limit_s, **timing_out(q),
        "options": [{"id": o.id, "letter": o.letter, "text": o.text, "is_correct": o.is_correct,
                     **option_code(a, o, request)} for o in q.options],
    } for q in a.questions]
    return out


def _write_questions(a: Assessment, questions: list[QuestionIn]) -> None:
    a.questions.clear()
    for qi, q in enumerate(questions):
        question = Question(position=qi, text=q.text.strip(), explanation=(q.explanation or "").strip() or None,
                            source=q.source, time_limit_s=q.time_limit_s, answer_check=q.answer_check)
        question.options = [AnswerOption(position=oi, text=o.text.strip(), is_correct=o.is_correct)
                            for oi, o in enumerate(q.options)]
        a.questions.append(question)


# --------------------------------------------------------------------------- CRUD
@router.get("", summary="List assessments (role-aware)")
def list_assessments(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    advance_due(db)
    if user.role in ("admin", "trainer"):
        stmt = select(Assessment).order_by(Assessment.created_at.desc())
        if user.role == "trainer":
            stmt = stmt.where(Assessment.created_by == user.id)
        items = list(db.scalars(stmt.options(selectinload(Assessment.questions), selectinload(Assessment.creator))))
        stats = _stats(db, [a.id for a in items])
        counts = Counter(sess.series_key(a) for a in db.scalars(select(Assessment)))
        return [summary_out(db, a, stats.get(a.id, (0, 0, 0)), counts.get(sess.series_key(a), 1)) for a in items]
    if user.role not in sess.PARTICIPANT_ROLES:
        raise HTTPException(403, "Assessments are available to trainers, employees and interns.")
    out = []
    mine = dict(db.execute(select(Submission.assessment_id, func.count(Submission.id))
                           .where(Submission.intern_id == user.id).group_by(Submission.assessment_id)).all())
    tries = {x.assessment_id: x for x in db.scalars(select(AssessmentAttempt)
                                                    .where(AssessmentAttempt.user_id == user.id))}
    for a in db.scalars(select(Assessment).where(Assessment.status != "draft").order_by(Assessment.starts_at.desc())
                        .options(selectinload(Assessment.questions), selectinload(Assessment.creator))):
        if not sess.is_participant(db, a, user):
            continue
        out.append({
            "id": a.id, "title": a.title, "description": a.description, "topic": a.topic,
            "difficulty": a.difficulty, "state": state_of(a), "starts_at": iso_utc(a.starts_at),
            "ends_at": iso_utc(a.ends_at), "question_count": len(a.questions), "answered": mine.get(a.id, 0),
            "results_released": a.results_released, "created_by": a.creator.full_name if a.creator else None,
            "session_no": a.session_no or 1, "session_label": a.session_label, "mode": a.mode or "qr",
            "duration_min": xs.of(a)["duration_min"] if a.mode == "mobile" else None,
            "attempt": (lambda t: {"status": t.status, "end_reason": t.end_reason} if t else None)(tries.get(a.id)),
        })
    return out


def score_visible(a: Assessment, att: AssessmentAttempt | None) -> bool:
    """Scores appear after the trainer releases them, or right after a mobile exam when it is configured that way.
    Correct answers never appear before the release (see my_assessment)."""
    if a.results_released:
        return True
    return bool(a.mode == "mobile" and att is not None and att.status == "submitted"
                and xs.of(a)["show_score"] == "immediate")


@router.get("/my-results", summary="My released assessment results (intern)")
def my_results(user: User = Depends(require_participant), db: Session = Depends(get_db)):
    """Scores of every assessment whose results the trainer has released, newest first. Unreleased assessments
    are listed without a score so the intern can see what is still awaiting results."""
    settle(db)
    rows = db.execute(select(Submission.assessment_id, func.count(Submission.id),
                             func.sum(case((Submission.is_correct.is_(True), 1), else_=0)))
                      .where(Submission.intern_id == user.id).group_by(Submission.assessment_id)).all()
    mine = {aid: (int(n or 0), int(c or 0)) for aid, n, c in rows}
    out = []
    for a in db.scalars(select(Assessment).where(Assessment.id.in_(list(mine) or [-1]), Assessment.status != "draft")
                        .options(selectinload(Assessment.questions)).order_by(Assessment.starts_at.desc())):
        answered, correct = mine[a.id]
        total = len(a.questions)
        att = att_svc.find(db, a.id, user.id)
        disqualified = att is not None and att.decision == "disqualified"
        released = score_visible(a, att) and not disqualified
        sc = att_svc.score(a, correct, answered) if a.mode == "mobile" else None
        out.append({"id": a.id, "title": a.title, "topic": a.topic, "mode": a.mode or "qr",
                    "disqualified": bool(a.results_released and disqualified),
                    "marks": sc["marks"] if sc and released else None,
                    "max_marks": sc["max_marks"] if sc and released else None,
                    "passed": sc["passed"] if sc and released else None, "session_label": a.session_label,
                    "state": state_of(a), "starts_at": iso_utc(a.starts_at), "ends_at": iso_utc(a.ends_at),
                    "question_count": total, "answered": answered, "results_released": released,
                    "score": correct if released else None,
                    "percentage": (sc["percentage"] if sc else round(100 * correct / total, 1))
                    if released and total else None})
    return out


def _apply_mode(db: Session, a: Assessment, body: AssessmentIn, user: User) -> None:
    if body.mode:
        a.mode = body.mode
    if body.exam_settings is not None:
        a.exam_settings = body.exam_settings.model_dump()
    if body.audience is not None:
        values = body.audience.get("values") or []
        if not isinstance(values, list) or len(values) > 2000:
            raise HTTPException(422, "Invalid participant list.")
        a.audience = sess.audience_from(db, body.audience, user, a.audience)
    if a.mode == "mobile":
        a.delivery = "self_paced"                # one overall countdown per person instead of question timers
        a.exam_settings = a.exam_settings or xs.ExamSettingsIn().model_dump()
    elif xs.trainer_paced(a):
        a.delivery = "live"                      # the trainer starts (and with "scan first" reveals) each question


@router.post("", status_code=201, summary="Create assessment (draft)")
def create(body: AssessmentIn, request: Request, user: User = Depends(require_staff_trainer),
           db: Session = Depends(get_db)):
    s, e = _times(body.starts_at, body.ends_at)
    a = Assessment(title=body.title.strip(), description=body.description, topic=body.topic,
                   difficulty=body.difficulty, creation_mode=body.creation_mode, delivery=body.delivery,
                   starts_at=s, ends_at=e, created_by=user.id)
    _apply_mode(db, a, body, user)
    _write_questions(a, body.questions)
    db.add(a)
    db.flush()
    audit(db, user, "assessment.created", f"Created assessment “{a.title}” ({len(a.questions)} questions)",
          entity_type="assessment", entity_id=a.id, request=request)
    db.commit()
    return full_out(db, a, request)


@router.get("/{aid}", summary="Assessment details (trainer view with answer key)")
def get_one(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    return full_out(db, a, request)


@router.put("/{aid}", summary="Replace assessment content (draft only)")
def update(aid: int, body: AssessmentIn, request: Request, user: User = Depends(require_staff_trainer),
           db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    if a.status != "draft":
        raise HTTPException(409, "Published assessments cannot be edited. Close it and create a new version.")
    a.starts_at, a.ends_at = _times(body.starts_at, body.ends_at)
    for f in ("title", "description", "topic", "difficulty", "creation_mode", "delivery"):
        setattr(a, f, getattr(body, f))
    _apply_mode(db, a, body, user)
    _write_questions(a, body.questions)
    audit(db, user, "assessment.updated", f"Edited assessment “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    db.commit()
    return full_out(db, a, request)


@router.patch("/{aid}/schedule", summary="Change start/end time")
def schedule(aid: int, body: ScheduleIn, request: Request, user: User = Depends(require_staff_trainer),
             db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    a.starts_at, a.ends_at = _times(body.starts_at, body.ends_at)
    if a.status == "closed" and state_of(a) != "ended":
        a.status = "published"
    if a.mode == "mobile":                        # running attempts follow the new end time
        for t in db.scalars(select(AssessmentAttempt).where(AssessmentAttempt.assessment_id == a.id,
                                                            AssessmentAttempt.status == "in_progress")):
            t.deadline_at = att_svc.deadline(a, t.started_at)
    audit(db, user, "assessment.scheduled", f"Rescheduled “{a.title}”", entity_type="assessment", entity_id=a.id,
          request=request)
    db.commit()
    return full_out(db, a, request)


def fix_participants(db: Session, a: Assessment, at: datetime) -> None:
    """Fix the participant list of a new kind of assessment. Those created before exam settings keep resolving live."""
    if a.exam_settings and aud_svc.freeze(db, a, at) == 0 and (a.audience or {}).get("mode") == "custom":
        raise HTTPException(422, "Nobody is selected: the chosen groups and people have no active member.")


@router.post("/{aid}/publish", summary="Publish assessment")
def publish(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    if a.status != "draft":
        raise HTTPException(409, "Assessment is already published.")
    if not a.questions:
        raise HTTPException(422, "Add at least one question before publishing.")
    for q in a.questions:
        if len(q.options) < 2 or sum(o.is_correct for o in q.options) != 1:
            raise HTTPException(422, f"Question {q.position + 1} needs at least two options and one correct answer.")
        if q.answer_check == "ai_unverified":
            raise HTTPException(422, f"Question {q.position + 1}: the answer was suggested by AI. Verify it before "
                                     "publishing.")
    a.status, a.published_at = "published", now_utc()
    fix_participants(db, a, a.published_at)
    advance(a, a.published_at)        # timed delivery: question 1 opens now (or at the scheduled start)
    announce(db, a, a.published_at)
    audit(db, user, "assessment.published", f"Published “{a.title}”", entity_type="assessment", entity_id=a.id,
          request=request)
    commit_push(db)
    return full_out(db, a, request)


@router.post("/{aid}/close", summary="Close assessment (stop accepting answers)")
def close(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    if a.status == "draft":
        raise HTTPException(409, "Draft assessments cannot be closed.")
    at = now_utc()
    running = _running_question(a, at)
    if running:
        running.closes_at = at
    if (waiting := _scanning_question(a, at)) is not None:       # never revealed: as if it had not been started
        _forget_scans(db, waiting)
    a.status = "closed"
    db.flush()
    ended = att_svc.finish_all(db, a, at, actor=user)       # saved answers are kept and scored
    audit(db, user, "assessment.closed", f"Closed “{a.title}”" + (f" ({ended} running attempts submitted)" if ended
                                                                  else ""),
          entity_type="assessment", entity_id=a.id, request=request)
    tell_question(db, a)
    commit_push(db)
    return full_out(db, a, request)


@router.post("/{aid}/release", summary="Release or hide results for interns")
def release(aid: int, released: bool, request: Request, user: User = Depends(require_staff_trainer),
            db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    if a.status == "draft":
        raise HTTPException(409, "Publish the assessment first.")
    if released and a.mode == "mobile" and state_of(a) != "ended":
        raise HTTPException(409, "End the assessment before releasing results: the correct answers would become "
                                 "visible while others are still writing.")
    a.results_released = released
    audit(db, user, "assessment.results_released" if released else "assessment.results_hidden",
          f"{'Released' if released else 'Hid'} results for “{a.title}”", entity_type="assessment", entity_id=a.id,
          request=request)
    db.commit()
    return full_out(db, a, request)


@router.delete("/{aid}", summary="Delete assessment and its submissions")
def delete(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    title = a.title
    db.delete(a)
    audit(db, user, "assessment.deleted", f"Deleted assessment “{title}”", entity_type="assessment", entity_id=aid,
          request=request)
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- results
def settle(db: Session) -> None:
    """Submit attempts whose time is over before anyone reads results (the ticker does the same in the background)."""
    if att_svc.expire_due(db, now_utc()):
        commit_push(db)


def _results(db: Session, a: Assessment) -> dict:
    settle(db)
    subs = list(db.scalars(select(Submission).where(Submission.assessment_id == a.id)
                           .order_by(Submission.submitted_at)))
    by_intern: dict[int, dict] = {}
    q_stats = {q.id: {"question_id": q.id, "position": q.position, "text": q.text, "responses": 0, "correct": 0,
                      "distribution": Counter()} for q in a.questions}
    for s in subs:
        st = by_intern.setdefault(s.intern_id, {
            "intern_id": s.intern_id, "full_name": s.intern.full_name, "username": s.intern.username,
            "answers": {}, "correct": 0, "answered": 0, "last_submitted_at": None})
        st["answers"][str(s.question_id)] = {"letter": s.option.letter, "text": s.option.text,
                                             "is_correct": s.is_correct, "submitted_at": iso_utc(s.submitted_at)}
        st["answered"] += 1
        st["correct"] += int(s.is_correct)
        st["last_submitted_at"] = iso_utc(s.submitted_at)
        qs = q_stats.get(s.question_id)
        if qs:
            qs["responses"] += 1
            qs["correct"] += int(s.is_correct)
            qs["distribution"][s.option.letter] += 1
    total_q = len(a.questions) or 1
    at = now_utc()
    rows = att_svc.rows(db, a, at, ended=state_of(a, at) == "ended")
    info = {r["user_id"]: r for r in rows}
    for uid, r in info.items():                     # took part without answering anything
        if uid not in by_intern and r["attempt_id"] and r["result"]:
            by_intern[uid] = {"intern_id": uid, "full_name": r["full_name"], "username": r["username"], "answers": {},
                              "correct": 0, "answered": 0, "last_submitted_at": None}
    interns = sorted(by_intern.values(), key=lambda x: (-x["correct"], x["full_name"]))
    for st in interns:
        x = info.get(st["intern_id"], {})
        st.update({k: x.get(k) for k in ("status", "decision", "decision_reason", "rank", "valid", "switches",
                                         "end_label", "code", "result")})
        st["score_pct"] = round(100 * st["correct"] / total_q, 1)
        st["accuracy_pct"] = round(100 * st["correct"] / st["answered"], 1) if st["answered"] else None
    questions = []
    for q in a.questions:
        qs = q_stats[q.id]
        qs["accuracy_pct"] = round(100 * qs["correct"] / qs["responses"], 1) if qs["responses"] else None
        qs["distribution"] = [{"letter": o.letter, "text": o.text, "is_correct": o.is_correct,
                               "count": qs["distribution"].get(o.letter, 0)} for o in q.options]
        questions.append(qs)
    n = len(subs)
    correct = sum(int(s.is_correct) for s in subs)
    total_interns = sess.participant_count(db, a)
    valid = [s for s in interns if s.get("decision") != "disqualified"]
    v_answered = sum(s["answered"] for s in valid)
    v_correct = sum(s["correct"] for s in valid)
    return {
        "official": att_svc.official(rows), "totals": att_svc.totals(rows),
        "assessment": summary_out(db, a), "generated_at": iso_utc(now_utc()),
        "total_interns": total_interns, "participants": len(interns), "submissions": n,
        "correct": correct, "incorrect": n - correct, "accuracy_pct": round(100 * v_correct / v_answered, 1) if v_answered else None,
        "average_score_pct": round(sum(s["score_pct"] for s in valid) / len(valid), 1) if valid else None,
        "interns": interns, "questions": questions,
        "recent": [{"full_name": s.intern.full_name, "question": s.question_id, "letter": s.option.letter,
                    "is_correct": s.is_correct, "submitted_at": iso_utc(s.submitted_at)} for s in subs[-10:][::-1]],
    }


@router.get("/{aid}/results", summary="Live results and analytics (trainer)")
def results(aid: int, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    return _results(db, a)


@router.get("/{aid}/results.csv", summary="Export results as CSV (trainer)")
def results_csv(aid: int, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    a = _get(db, aid)
    _can_manage(user, a)
    r = _results(db, a)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Intern", "Username", *[f"Q{q.position + 1}" for q in a.questions], "Correct", "Answered",
                "Score %", "Accuracy %", "Official result"])
    for st in r["interns"]:
        w.writerow([st["full_name"], st["username"],
                    *[(lambda x: f"{x['letter']} ({'✓' if x['is_correct'] else '✗'})" if x else "")(
                        st["answers"].get(str(q.id))) for q in a.questions],
                    st["correct"], st["answered"], st["score_pct"], st["accuracy_pct"],
                    "Disqualified" if st.get("decision") == "disqualified" else "Valid"])
    audit(db, user, "assessment.exported", f"Exported results of “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    db.commit()
    name = "".join(c if c.isalnum() else "_" for c in a.title)[:40]
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="results_{name}.csv"'})


# --------------------------------------------------------------------------- intern flow
def _option_from_payload(db: Session, payload: str) -> AnswerOption:
    token = extract_token(payload)
    o = db.scalar(select(AnswerOption).where(AnswerOption.qr_token == token))
    if not o:
        raise HTTPException(404, "This QR code is not an assessment answer.")
    return o


def _assert_open(a: Assessment, db: Session | None = None, q: Question | None = None,
                 at: datetime | None = None) -> None:
    st = state_of(a)
    if st == "draft":
        raise HTTPException(404, "This assessment is not available.")
    if st == "scheduled":
        raise HTTPException(409, f"“{a.title}” has not started yet.")
    if st == "ended":
        newer = None
        if db is not None and a.series_id:
            newer = db.scalar(select(Assessment).where(Assessment.series_id == a.series_id,
                                                       Assessment.session_no > (a.session_no or 1),
                                                       Assessment.status == "published")
                              .order_by(Assessment.session_no.desc()).limit(1))
        if newer is not None and state_of(newer) != "ended":
            raise HTTPException(409, {"reason": "old_session", "message":
                                      f"This QR code belongs to an earlier session of “{a.title}” (session "
                                      f"{a.session_no}) and no longer accepts answers. Scan the codes shown for the "
                                      f"current session."})
        if q is not None and a.delivery in TIMED_MODES and question_phase(q, at) == "ended":
            _assert_question_accepting(a, q, at or now_utc())         # "Time is up for question N" is more precise
        raise HTTPException(409, f"“{a.title}” has ended and no longer accepts answers.")


def _accepting(a: Assessment, q: Question, at: datetime) -> bool:
    """Whether this question takes answers from every participant at this instant."""
    return state_of(a, at) == "active" and (a.delivery not in TIMED_MODES or question_phase(q, at) == "running")


def _usable_grant(db: Session, user: User, a: Assessment, q: Question, at: datetime) -> RescanGrant | None:
    """The intern's approved, still-valid rescan permission for this question (expiring it if its time is over)."""
    g = sess.find_open(db, user.id, q.id)
    if g is None:
        return None
    accepting = _accepting(a, q, at)
    sess.refresh(db, g, a, q, at, accepting)
    return g if sess.grant_window_valid(g, a, q, at, accepting) else None


def _scan_context(db: Session, payload: str, user: User, at: datetime):
    """Shared checks for preview and submit, so what the intern confirms is exactly what the server accepts."""
    o = _option_from_payload(db, payload)
    if xs.single(o.question.assessment):
        raise HTTPException(409, {"reason": "single_qr", "message": "This assessment has one QR code per question. "
                                  "Scan the code on the big screen, then choose your answer."})
    return o, *_question_context(db, o.question, user, at)


def _question_context(db: Session, q: Question, user: User, at: datetime, *, scanning: bool = False):
    """Everything that does not depend on the kind of code: assignment, attempt, the question's time, earlier answer.
    scanning: the phase "scan first" is enough (the code is being scanned, nothing is answered)."""
    a = q.assessment
    _sync(db, a, at)
    if a.status == "draft":
        raise HTTPException(404, "This assessment is not available.")
    sess.assert_participant(db, a, user)
    if a.mode == "mobile":
        raise HTTPException(409, {"reason": "mobile_mode", "message": f"“{a.title}” is taken on your phone, not by "
                                  "scanning. Open it from Assessments."})
    _assert_not_terminated(att_svc.find(db, a.id, user.id))
    att_svc.assert_no_other(db, a, user.id)
    existing = db.scalar(select(Submission).where(Submission.intern_id == user.id, Submission.question_id == q.id))
    grant = _usable_grant(db, user, a, q, at)
    if grant is None:
        _assert_open(a, db, q, at)
        if not (scanning and xs.waits(a) and question_phase(q, at) == "scanning"):
            if scanning and xs.waits(a) and question_phase(q, at) == "running":
                raise HTTPException(409, {"reason": "scan_closed", "message": f"Question {q.position + 1} has already "
                                          "been revealed." if xs.board_letters(a) else f"Scanning for question "
                                          f"{q.position + 1} is closed. Wait for the next question."})
            _assert_question_accepting(a, q, at)
    return q, a, existing, grant


def _assert_not_terminated(att: AssessmentAttempt | None) -> None:
    if att is not None and att.status == "terminated":
        raise HTTPException(409, {"reason": "terminated", "message": "Your assessment was ended"
                                  + (f": {att.end_note}" if att.end_note else ".")
                                  + " No more answers are accepted. Your earlier answers are saved."})
    if att is not None and att.end_reason == "left_early":
        raise HTTPException(409, {"reason": "left", "message": "You left this assessment, so no more answers are "
                                  "accepted. Your earlier answers are saved. Only your trainer can let you back in."})


def _timing(q: Question, a: Assessment, grant: RescanGrant | None, at: datetime) -> dict | None:
    if grant is not None and grant.window_until is not None:     # the intern's own rescan window
        start = grant.decided_at or at
        return {"duration_s": max(1, int((grant.window_until - start).total_seconds())), "phase": "running",
                "opened_at": iso_ms(start), "closes_at": iso_ms(grant.window_until),
                "remaining_ms": max(0, int((grant.window_until - at).total_seconds() * 1000)), "individual": True}
    if a.delivery in TIMED_MODES:
        return {"duration_s": q.time_limit_s, **timing_out(q, at)}
    return None


def _duplicate_error(db: Session, user: User, q: Question, existing: Submission) -> HTTPException:
    g = sess.find_open(db, user.id, q.id)
    letter = shown_letter(q.assessment, user.id, existing.option)
    hint = (" Your rescan request is waiting for your trainer." if g is not None and g.status == "pending" else
            " If you scanned the wrong code by mistake, use “Request rescan” and your trainer can allow one more scan.")
    return HTTPException(409, {"reason": "duplicate",
                               "message": f"You already answered question {q.position + 1} with option "
                                          f"{letter}. Answers cannot be changed.{hint}"})


class IdentifyIn(BaseModel):
    payload: str = Field(..., min_length=1, max_length=500)
    assessment_id: int | None = None


@router.post("/scan/identify", summary="Letter of an answer QR seen by the scanner (never its text)")
def identify(body: IdentifyIn, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    """Asked once for every code the camera sees, before anything is chosen. Says only what is printed beside the code
    and whether it belongs to an assessment of this person; choosing and confirming check everything again."""
    if qr_kind(body.payload) == "q":
        return _identify_question(db, body, user)
    try:
        o = _option_from_payload(db, body.payload)
    except HTTPException:
        return {"type": "other", "valid": False}
    a = o.question.assessment
    if xs.single(a):
        return {"type": "answer", "valid": False}
    valid = (a.status == "published" and a.mode != "mobile" and sess.is_participant(db, a, user)
             and body.assessment_id in (None, a.id) and state_of(a, now_utc()) == "active")
    if not valid:
        return {"type": "answer", "valid": False}
    return {"type": "answer", "valid": True, "letter": o.letter, "question": o.question.position + 1,
            "options": len(o.question.options), "assessment_id": a.id}


@router.get("/scan/preview", summary="Describe a scanned answer QR before submitting (intern)")
def scan_preview(payload: str, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    at = now_utc()
    o, q, a, existing, grant = _scan_context(db, payload, user, at)
    db.commit()                                   # persists a lazily expired rescan permission
    private = xs.private(a)                       # only letters on the phone: the texts are not even sent
    return {
        "private": private,
        "server_now": iso_ms(at), "delivery": a.delivery, "timing": _timing(q, a, grant, at),
        "assessment": {"id": a.id, "title": a.title, "session_no": a.session_no or 1,
                       "session_label": a.session_label},
        "question": {"id": q.id, "number": q.position + 1, "text": None if private else q.text,
                     "total": len(a.questions)},
        "option": {"letter": o.letter, "text": None if private else o.text},  # never includes correctness
        "already_answered": ({"letter": existing.option.letter, "text": None if private else existing.option.text,
                              "submitted_at": iso_utc(existing.submitted_at)} if existing else None),
        "rescan": ({"id": grant.id, "window_until": iso_utc(grant.window_until)} if grant is not None else None),
    }


@router.post("/scan", summary="Submit a confirmed answer (intern)")
def submit(body: ScanIn, request: Request, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    at = now_utc()  # one server timestamp decides the deadline checks and the recorded submission time
    o, q, a, existing, grant = _scan_context(db, body.qr_payload, user, at)
    return _record(db, request, user, o, q, a, existing, grant, at, body.channel)


def _record(db: Session, request: Request, user: User, o: AnswerOption, q: Question, a: Assessment,
            existing: Submission | None, grant: RescanGrant | None, at: datetime, channel: str) -> dict:
    """Store a confirmed answer, whichever kind of code it came from. The first one is final."""
    if a.exam_settings:                             # serialise with a termination that happens at the same moment
        att = att_svc.find(db, a.id, user.id)
        if att is None:
            try:
                att_svc.create(db, a, user.id, at)
            except IntegrityError:
                db.rollback()
                raise HTTPException(409, {"reason": "retry", "message": "Please confirm your answer again."})
        else:
            _assert_not_terminated(att_svc.lock(db, att.id))
        after_commit(db, lambda: hub.to_watchers(a.id, {"type": "monitor", "assessment_id": a.id, "user_id": user.id,
                                                        "what": "answer"}))
    if existing and grant is None:
        raise _duplicate_error(db, user, q, existing)
    if grant is not None:
        # Exactly one more confirmed answer: the conditional UPDATE inside consume() lets only one request win.
        if not sess.consume(db, grant, o, at):
            db.rollback()
            raise HTTPException(409, {"reason": "rescan_used", "message": "This rescan permission has already been "
                                      "used or withdrawn."})
        if existing:
            previous = existing.option.letter
            existing.option_id, existing.is_correct, existing.submitted_at, existing.channel = o.id, o.is_correct, at, channel
            sub = existing
        else:
            previous = None
            sub = Submission(assessment_id=a.id, question_id=q.id, option_id=o.id, intern_id=user.id,
                             is_correct=o.is_correct, submitted_at=at, channel=channel)
            db.add(sub)
        audit(db, user, "assessment.rescan_used", f"Q{q.position + 1} of “{a.title}”: "
              f"{previous or 'no answer'} → {o.letter} (authorised rescan #{grant.id})", entity_type="assessment",
              entity_id=a.id, details={"grant_id": grant.id}, request=request)
    else:
        sub = Submission(assessment_id=a.id, question_id=q.id, option_id=o.id, intern_id=user.id,
                         is_correct=o.is_correct, submitted_at=at, channel=channel)
        db.add(sub)
    try:
        commit_push(db)  # UNIQUE(intern_id, question_id) guarantees first-answer-wins under races
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, {"reason": "duplicate", "message": "An answer for this question was already recorded."})
    answered = db.scalar(select(func.count(Submission.id)).where(Submission.intern_id == user.id,
                                                                 Submission.assessment_id == a.id))
    return {"ok": True, "assessment": {"id": a.id, "title": a.title}, "question_number": q.position + 1,
            "question_id": q.id, "replaced": grant is not None and existing is not None,
            "option": {"letter": shown_letter(a, user.id, o), "text": None if xs.private(a) else o.text},
            "submitted_at": iso_utc(sub.submitted_at),
            "progress": {"answered": answered, "total": len(a.questions)}}


# ---- one QR code per question: scan the question, then choose a letter on the phone
def _assert_camera_agreed(db: Session, a: Assessment, user: User) -> AssessmentAttempt | None:
    att = att_svc.find(db, a.id, user.id)
    if xs.camera_on(a):
        row = aud_svc.row(db, a.id, user.id)
        if not (row and row.camera_exempt) and (att is None or att.camera_consent_at is None):
            raise HTTPException(403, {"reason": "camera_consent", "message": "This assessment uses your front camera "
                                      "while you wait and answer. Please read the notice and agree first."})
    return att


def letter_order(user_id: int, q: Question) -> list[str]:
    """Where the letter buttons are on one person's phone: its own order for every person and question, the same after
    every refresh. Only the places change; every letter still means the answer shown beside it on the projector."""
    letters = [o.letter for o in q.options]
    seed = hashlib.sha256(f"{get_settings().jwt_secret}|order|{user_id}|{q.id}".encode()).digest()
    random.Random(seed).shuffle(letters)
    return letters


def label_order(user_id: int, q: Question) -> list[str]:
    """Board Question: the letter printed at each place on one person's phone. The answers are already in the person's
    own order (letter_order); the labels are shuffled too, with their own seed, so a phone never simply reads A, B, C...
    from top to bottom. Stable after every refresh."""
    labels = [chr(65 + i) for i in range(len(q.options))]
    seed = hashlib.sha256(f"{get_settings().jwt_secret}|labels|{user_id}|{q.id}".encode()).digest()
    shuffled = labels[:]
    random.Random(seed).shuffle(shuffled)
    if shuffled == labels and len(labels) > 1:       # never the plain sequence: move every label one place on
        shuffled = labels[1:] + labels[:1]
    return shuffled


def shown_letter(a: Assessment, user_id: int, o: AnswerOption) -> str:
    """The letter this person saw beside an answer. Board Question: the answers are in the person's own order and carry
    that person's own shuffled labels, so the same answer has another letter on every phone. Everywhere else it is the
    answer's own letter."""
    if not xs.board_question(a):
        return o.letter
    return label_order(user_id, o.question)[letter_order(user_id, o.question).index(o.letter)]


def option_shown_as(a: Assessment, user_id: int, q: Question, letter: str) -> AnswerOption | None:
    """The answer behind the letter a person pressed (Board Question: that person's own labels and order)."""
    letter = letter.upper()
    if xs.board_question(a):
        labels = label_order(user_id, q)
        if letter not in labels:
            return None
        letter = letter_order(user_id, q)[labels.index(letter)]
    return next((o for o in q.options if o.letter == letter), None)


def choices_for(user_id: int, q: Question) -> list[dict]:
    """Board Question: the answer texts for one phone, in that person's own order and with that person's own labels.
    Never whether one is correct."""
    by_letter = {o.letter: o for o in q.options}
    return [{"letter": lab, "text": by_letter[x].text} for lab, x in zip(label_order(user_id, q), letter_order(user_id, q))]


def _note_scan(db: Session, a: Assessment, q: Question, user: User, at: datetime) -> dict:
    """"Scan first": remember that this person is ready. Nothing about the question is told, not even its letters."""
    att = _assert_camera_agreed(db, a, user)
    if att is None:                                   # scanned with the phone's own camera, before the page joined
        try:
            att_svc.create(db, a, user.id, at)
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, {"reason": "retry", "message": "Please scan the code again."})
    out = {"server_now": iso_ms(at), "ready": True, "answer_pass": None, "already_answered": None,
           "assessment": {"id": a.id, "title": a.title, "session_label": a.session_label},
           "question": {"id": q.id, "number": q.position + 1, "total": len(a.questions)}}
    aid, qid, uid = a.id, q.id, user.id
    if db.scalar(select(QuestionScan.id).where(QuestionScan.question_id == qid, QuestionScan.user_id == uid)) is None:
        db.add(QuestionScan(assessment_id=aid, question_id=qid, user_id=uid, scanned_at=at))
    after_commit(db, lambda: hub.to_watchers(aid, {"type": "monitor", "assessment_id": aid, "user_id": uid,
                                                   "what": "ready"}))
    try:
        commit_push(db)
    except IntegrityError:                            # two tabs at once: already noted
        db.rollback()
    return out


class AnswerIn(BaseModel):
    answer_pass: str = Field(..., min_length=20, max_length=80)
    letter: str = Field(..., min_length=1, max_length=1)
    channel: Literal["camera", "link", "scanner", "upload"] = "camera"


def _context_from_code(db: Session, payload: str, user: User, at: datetime, aid: int | None):
    """_question_context for a scanned code. Assignment and time are checked first, so the person learns the real reason."""
    token = extract_token(payload)
    found = codes.read_code(token)
    q = db.get(Question, found) if found else None
    if q is None or not xs.single(q.assessment) or xs.no_qr(q.assessment):
        raise HTTPException(404, {"reason": "unknown_code", "message": "This is not the QR code of a question."})
    if aid is not None and q.assessment_id != aid:
        raise HTTPException(409, {"reason": "other_assessment", "message": "This code belongs to another assessment."})
    ctx = _question_context(db, q, user, at, scanning=True)
    if not codes.is_current(token, q.id, *question_run(q.assessment, q, at)):
        raise HTTPException(409, {"reason": "code_expired", "message": "This code has expired. Scan the code that is "
                                  "on the big screen now."})
    return ctx


def _identify_question(db: Session, body: IdentifyIn, user: User) -> dict:
    """The scanner asks before it stops: says why a code cannot be used, so the person knows where to point."""
    at = now_utc()
    try:
        q, a, existing, grant = _context_from_code(db, body.payload, user, at, body.assessment_id)
        if existing and grant is None:
            raise HTTPException(409, f"You already answered question {q.position + 1}.")
    except HTTPException as exc:
        if exc.status_code == 403:                                    # nothing about somebody else's assessment
            return {"type": "question", "valid": False, "message": "This code is not part of your assessment."}
        d = exc.detail
        return {"type": "question", "valid": False, "message": d["message"] if isinstance(d, dict) else d}
    return {"type": "question", "valid": True, "question": q.position + 1, "assessment_id": a.id}


@router.post("/scan/question", summary="Open a scanned question: the letters to choose from, never any text")
def open_question(body: IdentifyIn, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    at = now_utc()
    q, a, existing, grant = _context_from_code(db, body.payload, user, at, body.assessment_id)
    if xs.scan_first(a) and grant is None:
        return _note_scan(db, a, q, user, at)
    db.commit()
    closed = existing is not None and grant is None
    return {"server_now": iso_ms(at), "delivery": a.delivery, "timing": _timing(q, a, grant, at),
            "assessment": {"id": a.id, "title": a.title, "session_label": a.session_label},
            "question": {"id": q.id, "number": q.position + 1, "total": len(a.questions)},
            "letters": [o.letter for o in q.options],
            "answer_pass": None if closed else codes.pass_for(user.id, q.id, question_run(a, q, at)[0], at),
            "already_answered": {"letter": existing.option.letter, "submitted_at": iso_utc(existing.submitted_at)}
            if existing else None,
            "rescan": {"id": grant.id, "window_until": iso_utc(grant.window_until)} if grant is not None else None}


@router.post("/scan/answer", summary="Confirm a letter for the scanned question")
def answer_question(body: AnswerIn, request: Request, user: User = Depends(require_participant),
                    db: Session = Depends(get_db)):
    at = now_utc()
    found = codes.read_pass(body.answer_pass, user.id)
    q = db.get(Question, found[0]) if found else None
    if q is None or not xs.single(q.assessment):
        raise HTTPException(409, {"reason": "scan_again", "message": "Please scan the question's QR code again."})
    q, a, existing, grant = _question_context(db, q, user, at)
    if xs.scan_first(a) and grant is None and user.id not in ready_ids(db, q):
        raise HTTPException(409, {"reason": "not_scanned", "message": f"You did not scan question {q.position + 1} in "
                                  "time. Wait for the next question."})
    if xs.no_qr(a):
        _assert_camera_agreed(db, a, user)
    if not codes.pass_is_current(found[1], found[2], question_run(a, q, at)[0], a.delivery in TIMED_MODES, at):
        raise HTTPException(409, {"reason": "scan_again", "message": "Too much time has passed since you scanned. "
                                  "Please scan the question's QR code again."})
    o = option_shown_as(a, user.id, q, body.letter)
    if o is None:
        raise HTTPException(422, "This question does not have that answer.")
    return _record(db, request, user, o, q, a, existing, grant, at, body.channel)


class ReadyIn(BaseModel):
    assessment_id: int
    question_id: int


@router.post("/scan/ready", summary="Board Question and Answers: I am waiting for this question (no code to scan)")
def ready(body: ReadyIn, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    """The phone shows the waiting screen of the question the trainer opened: count this person as ready. Says nothing
    about the question, not even its letters."""
    a = _get(db, body.assessment_id)
    if a.status == "draft" or not xs.board_letters(a):
        raise HTTPException(409, {"reason": "not_waiting", "message": "This assessment has no waiting step."})
    q = _question(a, body.question_id)
    at = now_utc()
    if question_phase(q, at) != "scanning":
        sess.assert_participant(db, a, user)
        raise HTTPException(409, {"reason": "not_waiting", "message": f"Question {q.position + 1} is not waiting to be "
                                  "revealed."})
    q, a, existing, grant = _question_context(db, q, user, at, scanning=True)
    return _note_scan(db, a, q, user, at)


@router.get("/scan/status", summary="Which question is open for me now (numbers and letters only)")
def scan_status(assessment_id: int, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    """Tells the phone whether to show the scanner or the waiting screen. "Scan first": also the permission to answer,
    but only after the trainer revealed the question and only for people who scanned it in time."""
    a = _get(db, assessment_id)
    if a.status == "draft":
        raise HTTPException(404, "Assessment not found.")
    sess.assert_participant(db, a, user)
    at = now_utc()
    _sync(db, a, at)
    subs = {s.question_id: s for s in db.scalars(select(Submission).where(Submission.intern_id == user.id,
                                                                          Submission.assessment_id == a.id))}
    rescan = None
    first, wait = xs.scan_first(a), xs.waits(a)
    live = state_of(a, at) == "active"

    def permission(q: Question, grant: RescanGrant | None) -> dict:
        shuffled = xs.board_question(a)
        return {"id": q.id, "number": q.position + 1, "total": len(a.questions),
                "letters": label_order(user.id, q) if shuffled else
                letter_order(user.id, q) if xs.no_qr(a) else [o.letter for o in q.options],
                "choices": choices_for(user.id, q) if shuffled else None,
                "answer_pass": codes.pass_for(user.id, q.id, question_run(a, q, at)[0], at), "timing": _timing(q, a, grant, at),
                "already_answered": {"letter": shown_letter(a, user.id, subs[q.id].option)} if q.id in subs else None,
                "rescan": {"id": grant.id} if grant else None}
    for q in a.questions:
        if rescan is None and (g := sess.find_open(db, user.id, q.id)) is not None and g.status == "approved" \
                and _usable_grant(db, user, a, q, at):
            rescan = {"question": q.position + 1, "window_until": iso_ms(g.window_until)}
            if first or xs.no_qr(a):              # no code to scan: the trainer's permission is the way back in
                rescan["answer"] = permission(q, g)
    db.commit()
    cur = _running_question(a, at) if a.delivery in TIMED_MODES else None
    if wait and live and cur is None:
        cur = _scanning_question(a, at)
    waiting = wait and cur is not None and user.id in ready_ids(db, cur)
    ready = cur is not None and (xs.no_qr(a) or (first and waiting))
    att = att_svc.find(db, a.id, user.id)
    may = live and (att is None or att.status == "in_progress")
    nxt = next((q for q in a.questions if question_phase(q, at) == "pending"), None) if a.delivery in TIMED_MODES else None
    opens_at = (cur.closes_at if cur else timed_start(a)) if nxt and a.delivery == "timed" else None
    last = max(subs.values(), key=lambda s: s.submitted_at, default=None)
    return {"server_now": iso_ms(at), "state": state_of(a, at), "qr_format": "single" if xs.single(a) else "multiple",
            "timed": a.delivery in TIMED_MODES, "auto": a.delivery == "timed", "answered": len(subs),
            "total": len(a.questions),
            "presentation": xs.of(a)["presentation"] if xs.single(a) else "standard", "untimed": xs.untimed(a),
            "current": {"id": cur.id, "number": cur.position + 1, "duration_s": cur.time_limit_s,
                        "answered": cur.id in subs, **timing_out(cur, at), **({"ready": waiting} if wait else {})}
            if cur else None,
            "answer": permission(cur, None) if ready and may and cur.id not in subs and question_phase(cur, at) == "running"
            else None,
            "next": {"number": nxt.position + 1, "opens_at": iso_ms(opens_at)} if nxt else None,
            "last_answer": {"question_id": last.question_id, "number": last.option.question.position + 1,
                            "letter": shown_letter(a, user.id, last.option), "submitted_at": iso_utc(last.submitted_at)}
            if last else None,
            "rescan": rescan}


@router.get("/{aid}/me", summary="Intern progress and (if released) results")
def my_assessment(aid: int, user: User = Depends(require_participant), db: Session = Depends(get_db)):
    a = _get(db, aid)
    if a.status == "draft":
        raise HTTPException(404, "Assessment not found.")
    sess.assert_participant(db, a, user)
    settle(db)
    subs = {s.question_id: s for s in db.scalars(select(Submission).where(Submission.intern_id == user.id,
                                                                          Submission.assessment_id == a.id))}
    at_now = now_utc()
    latest_grant: dict[int, RescanGrant] = {}
    for g in db.scalars(select(RescanGrant).where(RescanGrant.intern_id == user.id, RescanGrant.assessment_id == a.id)
                        .order_by(RescanGrant.requested_at)):
        if g.status in sess.OPEN:
            sess.refresh(db, g, a, g.question, at_now, _accepting(a, g.question, at_now))
        latest_grant[g.question_id] = g
    db.commit()
    att = att_svc.find(db, a.id, user.id)
    settings = xs.of(a)
    disqualified = att is not None and att.decision == "disqualified"
    show_score = score_visible(a, att) and not disqualified
    # Correct answers appear only after the trainer's release.
    released = a.results_released and settings["show_answers"]
    private = xs.private(a) and not a.results_released and state_of(a, at_now) != "ended"
    questions = []
    # A mobile exam's questions are only sent by the exam itself, and afterwards once results are released.
    for q in (a.questions if a.mode != "mobile" or a.results_released else []):
        s = subs.get(q.id)
        item = {"id": q.id, "number": q.position + 1, "text": None if private else q.text,
                "answered": bool(s), "your_answer": {"letter": shown_letter(a, user.id, s.option),
                                                     "text": None if private else s.option.text,
                                                     "submitted_at": iso_utc(s.submitted_at)} if s else None}
        g = latest_grant.get(q.id)
        item["rescan"] = {"id": g.id, "status": g.status, "window_until": iso_utc(g.window_until),
                          "reason": g.reason} if g is not None else None
        item["can_request_rescan"] = bool(s) and not a.results_released and (g is None or g.status not in sess.OPEN)
        if released:
            correct = next((o for o in q.options if o.is_correct), None)
            item.update({"is_correct": s.is_correct if s else False,
                         "correct_answer": {"letter": shown_letter(a, user.id, correct), "text": correct.text}
                         if correct else None,
                         "explanation": q.explanation})
        questions.append(item)
    score = sum(1 for s in subs.values() if s.is_correct) if show_score else None
    at = now_utc()
    live = None
    if a.delivery in TIMED_MODES:
        st = state_of(a, at)
        for item, q in zip(questions, a.questions):
            phase = question_phase(q, at)
            item["phase"] = phase
            item["status"] = ("submitted" if item["answered"] else "active" if phase in ("running", "scanning") and st != "ended"
                              else "timed_out" if phase == "ended" else "upcoming")
            if phase in ("pending", "scanning") and st != "ended":
                item["text"] = None          # upcoming questions stay hidden until they open
        cur = _running_question(a, at) or (_scanning_question(a, at) if st == "active" else None)
        last = max((q for q in a.questions if question_phase(q, at) == "ended"), key=lambda q: q.closes_at, default=None)
        nxt = next((q for q in a.questions if question_phase(q, at) == "pending"), None)
        opens_at = None
        if nxt and a.delivery == "timed":
            opens_at = cur.closes_at if cur else (timed_start(a) if not last else None)
        live = {"server_now": iso_ms(at), "auto": a.delivery == "timed",
                "current": {"id": cur.id, "number": cur.position + 1, "text": None if private else cur.text, "duration_s": cur.time_limit_s,
                            "answered": cur.id in subs, **timing_out(cur, at)} if cur else None,
                "next": {"number": nxt.position + 1, "duration_s": nxt.time_limit_s,
                         "opens_at": iso_ms(opens_at)} if nxt else None,
                "last_ended": {"number": last.position + 1, "closes_at": iso_ms(last.closes_at)} if last else None,
                "completed": st == "ended"}
    return {"id": a.id, "title": a.title, "description": a.description, "state": state_of(a),
            "delivery": a.delivery, "live": live, "session_no": a.session_no or 1, "session_label": a.session_label,
            "starts_at": iso_utc(a.starts_at), "ends_at": iso_utc(a.ends_at), "results_released": a.results_released,
            "answers_released": released, "mode": a.mode or "qr", "settings": xs.public(a), "score_visible": show_score,
            "disqualified": {"reason": att.decision_reason} if disqualified and a.results_released else None,
            "attempt": {"status": att.status, "end_reason": att.end_reason, "end_note": att.end_note,
                        "end_label": att_svc.END_LABEL.get(att.end_reason), "started_at": iso_utc(att.started_at),
                        "finished_at": iso_utc(att.finished_at), "warnings": att.warnings,
                        "switches": att.switch_count} if att else None,
            "result": att_svc.score(a, score, len(subs)) if show_score and a.mode == "mobile" else None,
            "answered": len(subs), "total": len(a.questions), "score": score,
            "score_pct": (None if not show_score or not a.questions else att_svc.score(a, score, len(subs))["percentage"]
                          if a.mode == "mobile" else round(100 * score / len(a.questions), 1)),
            "questions": questions}


# --------------------------------------------------------------------------- live timed questions
class DurationIn(BaseModel):
    seconds: int = Field(..., ge=1, le=MAX_DURATION_S, description="Any whole number of seconds, 1 to 5999")


class StartIn(BaseModel):
    question_id: int
    seconds: int | None = Field(None, ge=1, le=MAX_DURATION_S, description="Optional duration override for this question")
    repeat: bool = Field(False, description="Sent again because no answer arrived: if the first one did, change nothing")


class QuestionRef(BaseModel):
    question_id: int


class DeliveryIn(BaseModel):
    delivery: Literal["self_paced", "live", "timed"]


class AdjustIn(BaseModel):
    add_seconds: int | None = Field(None, ge=-5999, le=5999, description="Add (or with a minus sign remove) time")
    remaining_s: int | None = Field(None, ge=1, le=5999, description="Set the remaining time exactly")


def _question(a: Assessment, qid: int) -> Question:
    q = next((q for q in a.questions if q.id == qid), None)
    if not q:
        raise HTTPException(404, "Question not found in this assessment.")
    return q


def _managed(db: Session, aid: int, user: User) -> Assessment:
    a = _get(db, aid)
    _can_manage(user, a)
    return a


def projector_view(a: Assessment) -> dict:
    """The trainer's choices for the projector: a question to go back to, and the answers released for the big screen."""
    v = a.projector_view or {}
    return {"question": v.get("question"), "answers": list(v.get("answers") or [])}


def _joined(db: Session, a: Assessment) -> int:
    """Projector assessment: people who opened it on their phone and may answer (they are ready)."""
    return db.scalar(select(func.count(AssessmentAttempt.id)).where(AssessmentAttempt.assessment_id == a.id,
                                                                    AssessmentAttempt.status == "in_progress")) or 0


def live_out(db: Session, a: Assessment, request: Request | None, at: datetime | None = None) -> dict:
    at = at or now_utc()
    per_option = dict(db.execute(select(Submission.option_id, func.count(Submission.id))
                                 .where(Submission.assessment_id == a.id).group_by(Submission.option_id)).all())
    enrolled = sess.participant_count(db, a)
    running = _running_question(a, at)
    first, ended = xs.waits(a), state_of(a, at) == "ended"
    scans = dict(db.execute(select(QuestionScan.question_id, func.count(QuestionScan.id))
                            .where(QuestionScan.assessment_id == a.id).group_by(QuestionScan.question_id)).all()) if first else {}
    questions = []
    for q in a.questions:
        responses = sum(per_option.get(o.id, 0) for o in q.options)
        times = timing_out(q, at)
        if times["phase"] == "scanning" and ended:
            times["phase"] = "pending"
        # "Scan first": this answer feeds the big screen, so it holds no text before the question is revealed.
        hidden = first and not ended and times["phase"] in ("pending", "scanning")
        if hidden:
            questions.append({"id": q.id, "number": q.position + 1, "text": None, "explanation": None, "hidden": True,
                              "duration_s": q.time_limit_s, **times, "responses": 0, "participation_pct": 0, "options": [],
                              "option_count": len(q.options), "ready": scans.get(q.id, 0), "code": question_code(a, q, request, at)})
            continue
        questions.append({
            "id": q.id, "number": q.position + 1, "text": q.text, "explanation": q.explanation, "hidden": False,
            "option_count": len(q.options), "ready": scans.get(q.id, 0) if first else None,
            "duration_s": q.time_limit_s, **times, "responses": responses,
            "participation_pct": round(100 * responses / enrolled, 1) if enrolled else 0,
            "options": [{"id": o.id, "letter": o.letter, "text": o.text, "is_correct": o.is_correct,
                         "count": per_option.get(o.id, 0), **option_code(a, o, request)} for o in q.options],
            "code": question_code(a, q, request, at),
        })
    pending = [q for q in questions if q["phase"] == "pending"]
    start = timed_start(a)
    return {
        "server_now": iso_ms(at), "id": a.id, "title": a.title, "status": a.status, "state": state_of(a, at),
        "session_no": a.session_no or 1, "session_label": a.session_label, "actions": actions_for(a, at),
        "audience_summary": sess.audience_summary(a),
        "delivery": a.delivery, "auto": a.delivery == "timed",
        "qr_format": "single" if xs.single(a) else "multiple", "presentation": xs.of(a)["presentation"],
        "untimed": xs.untimed(a), "joined": _joined(db, a) if xs.no_qr(a) else None,
        "scanning_question_id": next((q["id"] for q in questions if q["phase"] == "scanning"), None),
        "starts_at": iso_ms(start if a.delivery == "timed" else a.starts_at),
        "next_opens_at": iso_ms(running.closes_at if running else start) if (pending and a.delivery == "timed"
                                                                            and (running or not any(q["phase"] == "ended" for q in questions))) else None,
        "total_duration_s": sum(q.time_limit_s for q in a.questions), "enrolled": enrolled, "running_question_id": running.id if running else None,
        "next_pending_id": pending[0]["id"] if pending else None, "max_duration_s": MAX_DURATION_S,
        "projector": {"connected": hub.projector_count(a.id), **projector_view(a)},
        "questions": questions,
    }


@router.get("/{aid}/live", summary="Live session state with server time (trainer)")
def live_state(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    return live_out(db, _managed(db, aid, user), request)


@router.patch("/{aid}/questions/{qid}/duration", summary="Set one question's countdown (any 1-5999 s)")
def set_duration(aid: int, qid: int, body: DurationIn, request: Request, user: User = Depends(require_staff_trainer),
                 db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    if a.status == "closed":
        raise HTTPException(409, "This assessment is closed.")
    q = _question(a, qid)
    if question_phase(q) not in ("pending", "scanning"):
        raise HTTPException(409, {"reason": "already_started",
                                  "message": f"Question {q.position + 1} has already been started; its duration is fixed."})
    q.time_limit_s = body.seconds
    db.commit()
    return live_out(db, a, request)


@router.post("/{aid}/durations", summary="Apply one countdown to every question that has not started yet")
def apply_duration_to_all(aid: int, body: DurationIn, request: Request, user: User = Depends(require_staff_trainer),
                          db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    if a.status == "closed":
        raise HTTPException(409, "This assessment is closed.")
    changed = 0
    for q in a.questions:
        if question_phase(q) in ("pending", "scanning"):
            q.time_limit_s = body.seconds
            changed += 1
    audit(db, user, "assessment.durations", f"Set {changed} question timer(s) to {body.seconds}s in “{a.title}”",
          entity_type="assessment", entity_id=a.id, request=request)
    db.commit()
    out = live_out(db, a, request)
    out["updated"] = changed
    return out


@router.patch("/{aid}/delivery", summary="Switch between self-paced and live timed delivery")
def set_delivery(aid: int, body: DeliveryIn, request: Request, user: User = Depends(require_staff_trainer),
                 db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    if a.mode == "mobile":
        raise HTTPException(409, "A mobile assessment has one overall timer instead of a delivery mode.")
    if _running_question(a, now_utc()):
        raise HTTPException(409, "End the running question before changing the delivery mode.")
    if xs.scan_first(a) and body.delivery != "live":
        raise HTTPException(409, "“Scan first, reveal later” needs a trainer who reveals each question.")
    if xs.no_qr(a) and body.delivery != "live":
        raise HTTPException(409, "A projector assessment without QR codes needs a trainer who starts each question.")
    a.delivery = body.delivery
    at = now_utc()
    if body.delivery == "timed" and a.status == "published" and state_of(a, at) == "active":
        nxt = next((q for q in a.questions if q.opened_at is None), None)
        if nxt:                           # continue from now, never "catch up" from an old start time
            nxt.opened_at, nxt.closes_at = at, at + timedelta(seconds=nxt.time_limit_s)
        advance(a, at)
    audit(db, user, "assessment.delivery", f"“{a.title}” delivery set to {body.delivery}", entity_type="assessment",
          entity_id=a.id, request=request)
    tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request)


@router.post("/{aid}/live/start", summary="Start a question's countdown (server timestamps)")
def live_start(aid: int, body: StartIn, request: Request, user: User = Depends(require_staff_trainer),
               db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    if a.mode == "mobile":
        raise HTTPException(409, {"reason": "mobile_mode", "message": "A mobile assessment has one overall timer; "
                                  "questions are not started one by one."})
    if a.delivery == "timed":
        raise HTTPException(409, {"reason": "automatic", "message": "Questions in this assessment open automatically "
                                  "one after another. Switch delivery to trainer-paced to start them by hand."})
    st = state_of(a, at)
    if st != "active":
        raise HTTPException(409, {"reason": f"assessment_{st}", "message": {
            "draft": "Publish the assessment before starting questions.",
            "scheduled": "This assessment has not reached its start time yet.",
            "ended": "This assessment has ended."}.get(st, "This assessment is not open.")})
    q = _question(a, body.question_id)
    running = _running_question(a, at) or _scanning_question(a, at)
    if running and running.id == q.id and body.repeat:          # the first try arrived, only its answer was lost
        return live_out(db, a, request, at)
    if running and running.id != q.id:
        raise HTTPException(409, {"reason": "question_running", "running_question_id": running.id,
                                  "message": f"Question {running.position + 1} is still running. End it first."})
    if question_phase(q, at) != "pending":
        raise HTTPException(409, {"reason": "already_started",
                                  "message": f"Question {q.position + 1} has already been run."})
    if body.seconds:
        q.time_limit_s = body.seconds
    a.delivery = "live"
    if a.projector_view:                              # the projector follows the question that starts now
        a.projector_view = {**projector_view(a), "question": None}
    if first := xs.waits(a):
        q.scan_opened_at = at                         # only the code (or waiting) now; the time starts with live/reveal
    else:
        q.opened_at = at
        # Without a timer the question stays open until the trainer closes it (never longer than the longest timer).
        q.closes_at = at + timedelta(seconds=MAX_DURATION_S if xs.untimed(a) else q.time_limit_s)
    announce(db, a, at)                               # the first question is the start of a trainer-paced session
    audit(db, user, "assessment.question_started", f"{('Opened waiting for' if xs.board_letters(a) else 'Opened scanning for') if first else 'Started'} Q{q.position + 1} of “{a.title}” for {q.time_limit_s}s",
          entity_type="assessment", entity_id=a.id, details={"question_id": q.id, "seconds": q.time_limit_s},
          request=request)
    tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request, at)


@router.post("/{aid}/live/reveal", summary="“Scan first”: end scanning, show the question and start its countdown")
def live_reveal(aid: int, body: QuestionRef, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    q = _question(a, body.question_id)
    # Already revealed and still running: a second click, or a repeat because the first answer was lost on the way.
    # The time and everything else stay as they are.
    if xs.waits(a) and question_phase(q, at) == "running":
        return live_out(db, a, request, at)
    if not xs.waits(a) or state_of(a, at) != "active" or question_phase(q, at) != "scanning":
        raise HTTPException(409, {"reason": "not_scanning", "message": f"Question {q.position + 1} is not waiting to be "
                                  "revealed."})
    # Two clicks or two trainer screens: the first one sets the time, the second changes nothing.
    done = db.execute(sql_update(Question).where(Question.id == q.id, Question.opened_at.is_(None),
                                                 Question.scan_opened_at.is_not(None))
                      .values(opened_at=at, closes_at=at + timedelta(
                          seconds=MAX_DURATION_S if xs.untimed(a) else q.time_limit_s))
                      .execution_options(synchronize_session=False)).rowcount
    db.refresh(q)
    if done:
        n = len(ready_ids(db, q))
        audit(db, user, "assessment.question_revealed", f"Revealed Q{q.position + 1} of “{a.title}” for {q.time_limit_s}s "
              f"({n} ready)", entity_type="assessment", entity_id=a.id,
              details={"question_id": q.id, "ready": n}, request=request)
        tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request, at)


def _forget_scans(db: Session, q: Question) -> None:
    q.scan_opened_at = None
    db.execute(sql_delete(QuestionScan).where(QuestionScan.question_id == q.id))


@router.post("/{aid}/live/stop", summary="End the running question now")
def live_stop(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    q = _running_question(a, at)
    if not q:
        raise HTTPException(409, {"reason": "nothing_running", "message": "No question is running."})
    q.closes_at = at
    advance(a, at)      # timed delivery: the next question opens right now
    audit(db, user, "assessment.question_ended", f"Ended Q{q.position + 1} of “{a.title}” early",
          entity_type="assessment", entity_id=a.id, request=request)
    tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request, at)


@router.post("/{aid}/live/adjust", summary="Add/remove time on the running question, or set its remaining time")
def live_adjust(aid: int, body: AdjustIn, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    at = now_utc()
    q = _running_question(a, at)
    if not q:
        raise HTTPException(409, {"reason": "nothing_running", "message": "No question is running."})
    if (body.add_seconds is None) == (body.remaining_s is None):
        raise HTTPException(422, "Give either add_seconds or remaining_s.")
    new_close = at + timedelta(seconds=body.remaining_s) if body.remaining_s else q.closes_at + timedelta(seconds=body.add_seconds)
    new_close = max(new_close, at + timedelta(seconds=1))               # at least one second left
    total = (new_close - q.opened_at).total_seconds()
    if total > MAX_DURATION_S:
        raise HTTPException(422, f"A question can run for at most {MAX_DURATION_S // 60}:{MAX_DURATION_S % 60:02d}.")
    if a.ends_at and new_close > a.ends_at:
        raise HTTPException(409, "That would run past the assessment's end time.")
    q.closes_at = new_close
    q.time_limit_s = max(1, round(total))       # keeps the ring's full circle = the question's real duration
    audit(db, user, "assessment.question_adjusted",
          f"Q{q.position + 1} of “{a.title}” now closes in {int((new_close - at).total_seconds())}s",
          entity_type="assessment", entity_id=a.id, request=request)
    tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request, at)


@router.post("/{aid}/live/reset", summary="Return a started question to 'not started' (only if it has no answers)")
def live_reset(aid: int, body: QuestionRef, request: Request, user: User = Depends(require_staff_trainer),
               db: Session = Depends(get_db)):
    a = _managed(db, aid, user)
    if a.delivery == "timed":
        raise HTTPException(409, {"reason": "automatic", "message": "Automatic timed questions cannot be reset."})
    q = _question(a, body.question_id)
    if db.scalar(select(func.count(Submission.id)).where(Submission.question_id == q.id)):
        raise HTTPException(409, {"reason": "has_answers",
                                  "message": "Interns have already answered this question, so it cannot be reset."})
    q.opened_at = q.closes_at = None
    _forget_scans(db, q)
    if a.projector_view:                              # its answer must not be on the projector when it runs again
        v = projector_view(a)
        a.projector_view = {"question": None if v["question"] == q.id else v["question"],
                            "answers": [i for i in v["answers"] if i != q.id]}
    audit(db, user, "assessment.question_reset", f"Reset Q{q.position + 1} of “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    tell_question(db, a)
    commit_push(db)
    return live_out(db, a, request)


# --------------------------------------------------------------------------- AI
@router.post("/ai/distractors", summary="Mode A: AI generates incorrect options for a trainer's question")
def ai_distractors(body: DistractorIn, request: Request, user: User = Depends(require_staff_trainer),
                   db: Session = Depends(get_db)):
    need = body.num_options - 1
    correct = body.correct_answer
    profile = dx.classify(body.question, correct)          # 1. understand the question type first
    pool = dx.Candidates(profile, body.question)
    # Rule-based picks that are always right for this type (opposite truth value, classic concatenation slips).
    seeded = pool.add(dx.seeds(profile), limit=min(2, need))

    def check(d: AIDistractors):                            # 3. per-type validation, reasons fed back on retry
        before = len(pool.rejected)
        pool.add(d.distractors)
        if len(pool.items) < need:
            why = "; ".join(pool.rejected[before:][:6]) or "too few options"
            raise ValueError(f"Only {len(pool.items)} of the {need} distractors needed are usable so far "
                             f"(kept: {pool.items}). Rejected - {why}. Write {need - len(pool.items) + 1} NEW "
                             "distractors that follow the rules.")

    prompt = dx.build_prompt(profile, body.question, body.difficulty, want=need + 2)   # 2. type-specific prompt
    temperature = 0.5 if profile.kind == "conceptual" else 0.4
    note = None
    try:
        if len(pool.items) >= need:                         # nothing left for the model to do
            raise AIError("Rules produced every option.", 422)
        if dx.simple_arithmetic(body.question, correct):   # "1+1": computed locally, no external AI request
            raise AIError("Simple arithmetic is handled locally.", 422)
        result = generate_structured(prompt, AIDistractors, temperature=temperature, validator=check,
                                     system=dx.SYSTEM_PROMPT)
        provider, model, latency = result.provider, result.model, result.latency_ms
        note = "; ".join(result.notes) or None
    except AIError as exc:
        # 4. Complete the set deterministically where the question type allows it: when the model fell short, when
        # rules or arithmetic already decide the options, and when every AI model is temporarily unavailable.
        if not dx.can_fill(profile) or (exc.status_code != 422 and not exc.retryable):
            raise
        provider, model, latency = "local", "built-in rules", None
        if exc.status_code != 422:
            note = f"AI unavailable ({exc.message[:160]}) - options computed by the built-in rules instead."
    distractors = pool.items[:need]
    topped_up = seeded
    if len(distractors) < need:
        for extra in dx.fallbacks(profile):
            if len(pool.items) >= need:
                break
            topped_up += pool.add([extra])
        distractors = pool.items[:need]
    if len(distractors) < need:
        raise HTTPException(422, "The AI could not produce enough distinct, valid options. Try again or add them "
                                 "manually.")
    # The trainer's correct answer is kept verbatim; its position is randomised.
    options = [{"text": correct, "is_correct": True}] + [{"text": x, "is_correct": False} for x in distractors]
    random.SystemRandom().shuffle(options)
    audit(db, user, "ai.distractors", f"AI generated {need} distractors ({profile.label})", entity_type="question",
          request=request)
    db.commit()
    return {"distractors": distractors, "options": options, "correct_answer": correct,
            "kind": profile.kind, "language": profile.language, "kind_label": profile.label,
            "provider": provider, "model": model, "latency_ms": latency, "topped_up": topped_up,
            "rejected": pool.rejected[:10], "note": note}


@router.post("/ai/generate", summary="Mode B: AI generates a complete, verified assessment draft (waits for it)")
def ai_generate(body: GenerateIn, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    """Generates exactly `num_questions` validated and independently answer-checked questions where possible.
    Prefer the /ai/generate/jobs endpoints in the UI: they report live progress."""
    try:
        result = qgen.generate(body.spec())
    except AIError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    if not result["questions"]:
        raise HTTPException(422, "The AI did not return any usable question. " + " ".join(result["warnings"][:1]))
    _audit_generation(db, user, body, result, request)
    return result


def _audit_generation(db: Session, user: User, body: GenerateIn, result: dict, request: Request | None = None):
    audit(db, user, "ai.assessment_generated",
          f"AI generated {len(result['questions'])} of {body.num_questions} questions on “{body.topic[:80]}”",
          entity_type="assessment", details={"verified": result.get("verified"), "requests": result.get("requests"),
                                             "model": result.get("model")}, request=request)
    db.commit()


@router.post("/ai/generate/jobs", status_code=202, summary="Mode B with live progress: start a generation job")
def ai_generate_job(body: GenerateIn, user: User = Depends(require_staff_trainer)):
    uid = user.id

    def done(job: qgen.Job):
        if job.result:
            db = SessionLocal()
            try:
                actor = db.get(User, uid)
                _audit_generation(db, actor, body, job.result)
            finally:
                db.close()
    try:
        job = qgen.start_job(uid, body.spec(), on_done=done)
    except AIError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    return qgen.job_view(job)


@router.post("/ai/pdf/jobs", status_code=202, summary="Questions from a PDF: generate from study material, or import a paper")
def ai_pdf_job(file: UploadFile = File(...), kind: Literal["study", "paper"] = Form(...),
               num_questions: int = Form(10, ge=1, le=100), num_options: int = Form(4, ge=2, le=10),
               difficulty: Literal["easy", "medium", "hard", "mixed"] = Form("mixed"), avoid: str = Form("[]"),
               ai_consent: bool = Form(False, description="The trainer agreed to send document content to Google Gemini"),
               user: User = Depends(require_staff_trainer)):
    """Progress, cancel and result use the same /ai/generate/jobs/{id} endpoints. The PDF is processed in memory and
    never stored. Nothing is added to an assessment until the trainer has reviewed it."""
    from ..services import pdf_questions as pdf
    raw = file.file.read(pdf.MAX_BYTES + 1)
    try:
        existing = [str(x)[:500] for x in json.loads(avoid)][:100]
    except (ValueError, TypeError):
        raise HTTPException(422, "Invalid list of existing questions.") from None
    uid = user.id

    def done(job: qgen.Job):
        if not job.result:
            return
        with SessionLocal() as db:
            n = len(job.result["questions"])
            audit(db, db.get(User, uid), "ai.pdf_imported" if kind == "paper" else "ai.pdf_generated",
                  f"{'Imported' if kind == 'paper' else 'Generated'} {n} questions from a PDF",
                  entity_type="assessment", details={"requests": job.result["requests"], "model": job.result["model"],
                                                     "pages": job.result["document"]["pages"]})
            db.commit()
    try:
        job = pdf.start(uid, raw, kind, num_questions, num_options, difficulty, existing, done, ai_consent)
    except AIError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    return qgen.job_view(job)


@router.get("/ai/generate/jobs/{job_id}", summary="Progress of a generation job (accepted questions so far)")
def ai_generate_job_status(job_id: str, user: User = Depends(require_staff_trainer)):
    job = qgen.get_job(job_id, user.id)
    if not job:
        raise HTTPException(404, "Generation job not found (it may have expired).")
    return qgen.job_view(job)


@router.post("/ai/generate/jobs/{job_id}/cancel", summary="Stop a generation job; accepted questions are kept")
def ai_generate_job_cancel(job_id: str, user: User = Depends(require_staff_trainer)):
    job = qgen.get_job(job_id, user.id)
    if not job:
        raise HTTPException(404, "Generation job not found (it may have expired).")
    job.cancel.set()
    return qgen.job_view(job)
