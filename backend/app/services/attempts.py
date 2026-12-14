"""Attempts, server-side timing and scoring, monitoring incidents, warnings, terminations and decisions.

Every change starts with lock(): an UPDATE of the attempt row, which makes PostgreSQL hold a row lock and SQLite the
write lock, so "is it still in progress?" and the change that follows are atomic - two simultaneous terminations,
a submission racing a termination, or the same incident delivered twice have exactly one outcome.
"""
from __future__ import annotations

import random
import re
from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from ..models import (
    Assessment, AssessmentAttempt, AssessmentParticipant, AttemptAnswer, Employee, InternProfile, ProctorAction, ProctorEvent,
    Question, Submission, User, new_token,
)
from ..utils import audit, iso_ms, iso_utc, now_utc, to_local
from . import assessment_sessions as sess
from . import audience as aud_svc
from . import exam_settings as xs
from .realtime import after_commit, hub

HEARTBEAT_S = 15
DISCONNECTED_S = 45              # no heartbeat for this long = shown as disconnected
RELOAD_MS = 5000                 # leaving the page and being back this fast is a reload, not a switch
MERGE_MS = 1500                  # signals this close together belong to one incident

# client kind -> (category, rank). A stronger signal upgrades the incident it belongs to.
KINDS = {"focus_lost": ("suspected", 1), "fullscreen_exit": ("confirmed", 2), "page_left": ("confirmed", 3),
         "page_hidden": ("confirmed", 4)}
# Other incidents run beside an absence and have their own counters: kind -> (category, counter, merge window in ms).
# A new report of the same kind within the window continues the earlier incident instead of adding one.
SIDE = {"viewport_reduced": ("suspected", "overlay", 5000), "nav_blocked": ("navigation", "navigation", 1500),
        "camera_interrupted": ("camera", "camera", 3000), "multi_face": ("ai", "multi_face", None),
        "no_face": ("ai", "no_face", None), "camera_obstructed": ("ai", "obstructed", None)}
COUNTERS = ("overlay", "multi_face", "no_face", "obstructed", "camera", "network", "navigation")
CAMERA_COUNTERS = ("multi_face", "no_face", "obstructed", "camera")
OVERLAY_SAME_MS = 5000           # split screen reports a lost focus and a smaller page: one suspected incident
WARN_AGAIN_S = 20                # the same automatic message is not repeated within this time
MESSAGE = {
    "overlay": "Another window or a system panel may have covered the assessment. This was recorded. Close other "
               "windows and stay on this page.",
    "multi_face": "Multiple faces detected. Please ensure that you are alone while completing this assessment.",
    "no_face": "Your face is not visible. Please stay in view of the front camera.",
    "obstructed": "Your camera seems to be covered. Please uncover it and check the light.",
    "camera": "Your camera stopped. Please allow the camera again and keep it on.",
}
OVERLAY = "Suspected Circle to Search / External Overlay"      # never a certain identification: see the settings
KIND_LABEL = {
    "viewport_reduced": f"{OVERLAY} (page became much smaller, possibly split screen)",
    "nav_blocked": "Tried to open another page of the website",
    "camera_interrupted": "Camera stopped or was blocked",
    "multi_face": "More than one face seen (automatic, can be wrong)",
    "no_face": "No face seen (automatic, can be wrong)",
    "camera_obstructed": "Camera seems covered or too dark (automatic, can be wrong)",
    "page_hidden": "Exam page hidden (tab switch, app switch, minimised or screen locked)",
    "page_left": "Left the exam page (closed, or opened another address)",
    "fullscreen_exit": "Left full screen",
    "focus_lost": f"{OVERLAY} (page lost focus while it was visible)",
    "page_reload": "Page reloaded",
    "fullscreen_unavailable": "This browser cannot show the assessment in full screen",
    "connection_lost": "Connection or monitoring interrupted",
    "second_tab": "Exam opened in another tab or device",
}
END_LABEL = {
    "submitted": "Submitted by participant", "time_up": "Time ended", "assessment_ended": "Assessment ended by trainer",
    "violation_limit": "Ended automatically: page-switch limit reached", "trainer_terminated": "Ended by trainer",
    "camera_limit": "Ended automatically: camera interruption limit reached",
    "overlay_limit": "Ended automatically: limit of suspected overlays reached", "left_early": "Left by participant",
}
AUTO_ENDED = ("violation_limit", "camera_limit", "overlay_limit")
DECISIONS = {"approve": "approved", "flag": "flagged", "disqualify": "disqualified", "restore": "none"}


# --------------------------------------------------------------------------- basics
def lock(db: Session, attempt_id: int) -> AssessmentAttempt | None:
    db.execute(update(AssessmentAttempt).where(AssessmentAttempt.id == attempt_id)
               .values(rev=AssessmentAttempt.rev + 1).execution_options(synchronize_session=False))
    return db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.id == attempt_id)
                     .execution_options(populate_existing=True))


def find(db: Session, aid: int, uid: int) -> AssessmentAttempt | None:
    return db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.assessment_id == aid,
                                                     AssessmentAttempt.user_id == uid))


def deadline(a: Assessment, started: datetime) -> datetime:
    end = started + timedelta(minutes=xs.of(a)["duration_min"])
    return min(end, a.ends_at) if a.ends_at else end


_MOBILE_UA = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)


def looks_mobile(user_agent: str, touch_points: int) -> bool:
    """Convenience check only: a browser can claim to be anything. iPadOS reports itself as a Mac with touch."""
    return bool(_MOBILE_UA.search(user_agent or "")) or ("Macintosh" in (user_agent or "") and touch_points > 1)


def _changed(db: Session, a_id: int, uid: int, what: str, **extra) -> None:
    after_commit(db, lambda: hub.to_watchers(a_id, {"type": "monitor", "assessment_id": a_id, "user_id": uid,
                                                    "what": what, **extra}))


def _tell(db: Session, att: AssessmentAttempt, what: str, **extra) -> None:
    uid, aid, attempt_id = att.user_id, att.assessment_id, att.id
    after_commit(db, lambda: hub.to_user(uid, {"type": "attempt", "assessment_id": aid, "attempt_id": attempt_id,
                                               "what": what, **extra}))


def make_layout(a: Assessment, settings: dict) -> dict:
    rng = random.SystemRandom()
    qs = [q.id for q in a.questions]
    if settings["shuffle_questions"]:
        rng.shuffle(qs)
    opts = {}
    for q in a.questions:
        ids = [o.id for o in q.options]
        if settings["shuffle_options"]:
            rng.shuffle(ids)
        opts[str(q.id)] = ids
    return {"q": qs, "o": opts}


def create(db: Session, a: Assessment, user_id: int, at: datetime) -> AssessmentAttempt:
    """Add the person's only attempt. The caller handles IntegrityError (a parallel request created it first)."""
    s = xs.of(a)
    mobile = a.mode == "mobile"
    att = AssessmentAttempt(assessment_id=a.id, user_id=user_id, started_at=at, last_seen_at=at, report_key=new_token(),
                            deadline_at=deadline(a, at) if mobile else None,
                            layout=make_layout(a, s) if mobile else None)
    db.add(att)
    db.flush()
    _changed(db, a.id, user_id, "joined")
    _note_late_join(db, a, att, at)
    return att


def _note_late_join(db: Session, a: Assessment, att: AssessmentAttempt, at: datetime) -> None:
    """Chose "Not now" first and starts after all: the trainer is told, and the earlier choice stays in the history."""
    row = aud_svc.row(db, a.id, att.user_id)
    if row is None or row.released_at is None:
        return
    text = f"Chose “Not now” at {to_local(row.released_at):%I:%M %p}" + (f": {row.release_reason}" if row.release_reason
                                                                           else " (no reason given)")
    db.add(ProctorAction(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, kind="joined_late", reason=text,
                         created_at=at))
    db.flush()
    name, trainer, aid, title = db.get(User, att.user_id).full_name, a.created_by, a.id, a.title
    _changed(db, a.id, att.user_id, "joined_late", name=name, reason=text)
    after_commit(db, lambda: hub.to_user(trainer, {"type": "late_join", "assessment_id": aid, "title": title,
                                                   "name": name, "reason": text}))


# --------------------------------------------------------------------------- finishing and scoring
def score(a: Assessment, correct: int, answered: int) -> dict:
    s = xs.of(a)
    total = len(a.questions)
    marks = round(correct * s["marks"] - (answered - correct) * s["negative_marks"], 2)
    top = round(total * s["marks"], 2)
    pct = round(max(0.0, 100 * marks / top), 1) if top else 0.0
    return {"correct": correct, "incorrect": answered - correct, "unanswered": total - answered, "marks": marks,
            "max_marks": top, "percentage": pct, "passed": pct >= s["pass_pct"]}


def finish(db: Session, a: Assessment, attempt_id: int, reason: str, at: datetime, *, actor: User | None = None,
           note: str | None = None, event: ProctorEvent | None = None, request=None) -> bool:
    """End an attempt once. Saved answers are scored and copied to `submissions`. False if it had already ended."""
    att = lock(db, attempt_id)
    if att is None or att.status != "in_progress":
        return False
    terminated = reason in (*AUTO_ENDED, "trainer_terminated")
    end = min(at, att.deadline_at) if reason == "time_up" and att.deadline_at else at
    _note_silence(db, a, att, end)
    _close_open(db, a, att, end, final=True)
    att.status = "terminated" if terminated else "submitted"
    att.end_reason, att.end_note, att.finished_at = reason, (note or None), end
    att.ended_by = actor.id if actor else None
    att.camera_state = "off" if att.camera_state else None
    att.camera_faces = None
    if a.mode == "mobile":
        key = {o.id: o.is_correct for q in a.questions for o in q.options}
        have = set(db.scalars(select(Submission.question_id).where(Submission.intern_id == att.user_id,
                                                                   Submission.assessment_id == a.id)))
        answered = correct = 0
        for x in db.scalars(select(AttemptAnswer).where(AttemptAnswer.attempt_id == att.id,
                                                        AttemptAnswer.option_id.is_not(None))):
            if x.option_id not in key:
                continue
            answered += 1
            correct += int(key[x.option_id])
            if x.question_id not in have:
                db.add(Submission(assessment_id=a.id, question_id=x.question_id, option_id=x.option_id,
                                  intern_id=att.user_id, is_correct=key[x.option_id], submitted_at=x.updated_at,
                                  channel="mobile"))
        for k, v in score(a, correct, answered).items():
            setattr(att, k, v)
    if terminated:
        db.add(ProctorAction(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, kind="terminated",
                             reason=note or END_LABEL[reason], event_id=event.id if event else None,
                             actor_id=actor.id if actor else None, created_at=at))
        audit(db, actor, "assessment.terminated", f"{'Ended' if actor else 'Automatically ended'} the attempt of "
              f"{att.user.full_name} in “{a.title}”: {note or END_LABEL[reason]}", entity_type="assessment",
              entity_id=a.id, details={"attempt_id": att.id, "user_id": att.user_id, "reason": reason}, request=request)
    db.flush()
    _tell(db, att, "ended", reason=reason, note=note)
    aid, uid = a.id, att.user_id
    after_commit(db, lambda: hub.stop_camera(aid, uid))
    _changed(db, a.id, att.user_id, "ended", reason=reason, name=att.user.full_name)
    return True


def finish_all(db: Session, a: Assessment, at: datetime, reason: str = "assessment_ended",
               actor: User | None = None) -> int:
    ids = db.scalars(select(AssessmentAttempt.id).where(AssessmentAttempt.assessment_id == a.id,
                                                        AssessmentAttempt.status == "in_progress")).all()
    return sum(finish(db, a, i, reason, at, actor=actor) for i in ids)


def expire_due(db: Session, at: datetime) -> int:
    """Submit every attempt whose time is over, and every open attempt of a closed assessment."""
    due = db.execute(select(AssessmentAttempt.id, AssessmentAttempt.assessment_id, AssessmentAttempt.deadline_at)
                     .join(Assessment, Assessment.id == AssessmentAttempt.assessment_id)
                     .where(AssessmentAttempt.status == "in_progress",
                            (AssessmentAttempt.deadline_at <= at) | (Assessment.status == "closed")
                            | (Assessment.ends_at <= at))).all()
    n = 0
    for attempt_id, aid, dl in due:
        a = load(db, aid)
        n += finish(db, a, attempt_id, "time_up" if dl and dl <= at else "assessment_ended", at)
    return n


def next_deadline(db: Session) -> datetime | None:
    return db.scalar(select(func.min(AssessmentAttempt.deadline_at)).where(AssessmentAttempt.status == "in_progress"))


def load(db: Session, aid: int) -> Assessment | None:
    return db.get(Assessment, aid, options=[selectinload(Assessment.questions).selectinload(Question.options)])


# --------------------------------------------------------------------------- staying inside the assessment
def lock_state(db: Session, a: Assessment, uid: int, att: AssessmentAttempt | None = None) -> dict:
    """Whether this person is kept inside the assessment now. Only while it runs, only for people on its fixed list,
    and never after they finished, were stopped, or left through the emergency exit."""
    from ..routers.assessments import state_of
    att = att or find(db, a.id, uid)
    joined = att is not None
    complete = a.mode != "mobile" and answered_all(db, a, uid)
    locked = False
    if xs.locks(a) and not complete and state_of(a, now_utc()) == "active":
        if joined:
            locked = att.status == "in_progress"
        elif xs.of(a)["auto_open"]:
            row = aud_svc.row(db, a.id, uid)
            locked = row is not None and row.released_at is None
    row = None if joined else aud_svc.row(db, a.id, uid)
    return {"locked": locked, "joined": joined, "complete": complete, "declined": bool(row and row.released_at)}


def running_lock(db: Session, uid: int, other_than: int | None = None) -> Assessment | None:
    """The assessment this person has started and is being kept inside, if any."""
    for a in db.scalars(select(Assessment).join(AssessmentAttempt, AssessmentAttempt.assessment_id == Assessment.id)
                        .where(AssessmentAttempt.user_id == uid, AssessmentAttempt.status == "in_progress",
                               Assessment.status == "published").order_by(AssessmentAttempt.id)):
        if a.id != other_than and lock_state(db, a, uid)["locked"]:
            return a
    return None


def held_in(db: Session, uid: int) -> list[Assessment]:
    """The assessment(s) the rest of the website is closed for: the one the person has started, otherwise every one that
    was opened for them and waits to be started. Checked on each request, so closing or changing the page cannot avoid it."""
    started = running_lock(db, uid)
    if started is not None:
        return [started]
    return [a for a in db.scalars(
        select(Assessment).join(AssessmentParticipant, AssessmentParticipant.assessment_id == Assessment.id)
        .where(AssessmentParticipant.user_id == uid, AssessmentParticipant.released_at.is_(None),
               Assessment.status == "published", Assessment.announced_at.is_not(None)).order_by(Assessment.id))
        if lock_state(db, a, uid)["locked"]]


def assert_no_other(db: Session, a: Assessment, uid: int) -> None:
    other = running_lock(db, uid, a.id)
    if other is not None:
        from ..routers.assessments import path_of
        raise HTTPException(409, {"reason": "other_assessment", "assessment_id": other.id, "path": path_of(other),
                                  "message": f"You are taking “{other.title}” now. Finish or leave it first."})


def leave(db: Session, a: Assessment, user: User, reason: str | None, at: datetime, request=None) -> str:
    """Emergency exit, confirmed by the participant. Before starting it only opens the rest of the website again;
    after that it ends the attempt: saved answers are kept and scored, and the trainer sees who left, when and why."""
    att = find(db, a.id, user.id)
    reason = (reason or "").strip()[:300] or None
    if att is None:
        row = aud_svc.row(db, a.id, user.id)
        if row is not None and row.released_at is None:
            row.released_at, row.release_reason = at, reason
        elif row is not None:                        # the first choice is kept; a reason given later is added
            row.release_reason = row.release_reason or reason
        did = "released"
        _changed(db, a.id, user.id, "left", name=user.full_name)
    else:
        if not finish(db, a, att.id, "left_early", at, note=reason):
            raise HTTPException(409, {"reason": "ended", "message": "Your assessment has already ended."})
        did = "left"
    audit(db, user, "assessment.left", f"{'Left' if did == 'left' else 'Did not start'} “{a.title}” (emergency exit)"
          + (f": {reason}" if reason else ""), entity_type="assessment", entity_id=a.id,
          details={"started": att is not None}, request=request)
    return did


def readmit(db: Session, a: Assessment, uid: int, actor: User, at: datetime, request=None) -> None:
    """Let someone who left a QR assessment, or whose attempt ended for suspected overlays, continue. Answers, warnings,
    the clock and the history stay as they were; the overlay that ended the attempt is marked as a false alarm."""
    att = find(db, a.id, uid)
    reason = lock(db, att.id).end_reason if att else None
    if reason != "overlay_limit" and (a.mode == "mobile" or reason != "left_early"):
        raise HTTPException(409, "Only a person who left a QR assessment, or who was stopped for suspected overlays, "
                                 "can be let back in.")
    if att.decision == "disqualified":
        raise HTTPException(409, "Restore the disqualified result first.")
    if att.deadline_at and at >= att.deadline_at:
        raise HTTPException(409, "This person's time is over.")
    if reason == "overlay_limit":
        _forgive(db, att, actor, at)
        if a.mode == "mobile":                       # the saved answers are scored again when the attempt really ends
            db.execute(delete(Submission).where(Submission.assessment_id == a.id, Submission.intern_id == uid,
                                                Submission.channel == "mobile"))
            for k in ("correct", "incorrect", "unanswered", "marks", "max_marks", "percentage", "passed"):
                setattr(att, k, None)
    att.status, att.end_reason, att.end_note, att.finished_at, att.ended_by = "in_progress", None, None, None, None
    att.last_seen_at = at
    db.add(ProctorAction(attempt_id=att.id, assessment_id=a.id, user_id=uid, kind="readmitted", actor_id=actor.id,
                         created_at=at))
    audit(db, actor, "assessment.readmitted", f"Let {att.user.full_name} continue “{a.title}”",
          entity_type="assessment", entity_id=a.id, details={"user_id": uid}, request=request)
    _tell(db, att, "readmitted")
    _changed(db, a.id, uid, "joined")


def _forgive(db: Session, att: AssessmentAttempt, actor: User, at: datetime) -> None:
    ended = db.scalar(select(ProctorAction.event_id).where(ProctorAction.attempt_id == att.id,
                                                           ProctorAction.kind == "terminated")
                      .order_by(ProctorAction.id.desc()).limit(1))
    ev = db.get(ProctorEvent, ended) if ended else None
    if ev is not None:
        ev.review, ev.reviewed_by, ev.reviewed_at = "dismissed", actor.id, at
    recount_dismissed(db, att)


# --------------------------------------------------------------------------- answers (mobile)
def save_answers(db: Session, a: Assessment, att: AssessmentAttempt, items: list[dict], at: datetime) -> dict:
    """Store autosaved answers of a locked, in-progress attempt. Returns {saved: [...], rejected: [...]}."""
    valid = {q.id: {o.id for o in q.options} for q in a.questions}
    revisit = xs.of(a)["allow_revisit"]
    rows = {x.question_id: x for x in db.scalars(select(AttemptAnswer).where(AttemptAnswer.attempt_id == att.id))}
    saved, rejected = [], []
    for it in items:
        qid, oid = it["question_id"], it.get("option_id")
        if qid not in valid or (oid is not None and oid not in valid[qid]):
            rejected.append({"question_id": qid, "reason": "not_in_assessment"})
            continue
        x = rows.get(qid)
        if x is not None and x.locked:
            if x.option_id != oid:
                rejected.append({"question_id": qid, "reason": "locked", "option_id": x.option_id})
            else:
                saved.append(qid)
            continue
        if x is None:
            x = rows[qid] = AttemptAnswer(attempt_id=att.id, question_id=qid)
            db.add(x)
        x.option_id, x.marked, x.updated_at = oid, bool(it.get("marked")), at
        x.locked = bool(not revisit and it.get("final"))
        saved.append(qid)
    db.flush()
    _changed(db, a.id, att.user_id, "answer")
    return {"saved": saved, "rejected": rejected}


# --------------------------------------------------------------------------- monitoring incidents
def _ms(a: datetime, b: datetime) -> int:
    return max(0, int((b - a).total_seconds() * 1000))


def _count(db: Session, a: Assessment, att: AssessmentAttempt, ev: ProctorEvent, at: datetime, act: bool) -> None:
    """Count one incident once, then warn or end the attempt as configured."""
    if ev.counted:
        return
    sec = xs.of(a)["security"]
    att.switch_count += 1
    ev.counted, ev.number = True, att.switch_count
    db.flush()
    name, n, limit = att.user.full_name, att.switch_count, sec["limit"]
    _changed(db, a.id, att.user_id, "violation", group="switch", name=name, number=n, limit=limit,
             label=KIND_LABEL[ev.kind], alert=xs.alerts(sec), limit_reached=bool(limit and n >= limit))
    if not act or not xs.enforces(sec):
        return
    if n >= limit:
        db.flush()
        finish(db, a, att.id, "violation_limit", at, event=ev,
               note=f"The exam page was left {n} time{'s' if n != 1 else ''} (limit {limit}).")
    else:
        text = None
        if ev.kind == "fullscreen_exit":
            text = ("Final warning: if you leave full screen or the exam page once more, your exam will be submitted and locked."
                    if n == limit - 1 else "You left full screen. This was recorded like leaving the exam page. Please stay in full screen.")
        warn(db, a, att, None, text, at, final=n == limit - 1, event=ev)


def _bump(att: AssessmentAttempt, key: str, by: int = 1) -> int:
    att.counters = {**(att.counters or {}), key: max(0, (att.counters or {}).get(key, 0) + by)}
    return att.counters[key]


def overlays(att: AssessmentAttempt) -> int:
    """Suspected overlays that count against the limit: all recorded ones except those marked as a false alarm."""
    c = att.counters or {}
    return max(0, c.get("overlay", 0) - c.get("overlay_dismissed", 0))


def recount_dismissed(db: Session, att: AssessmentAttempt) -> None:
    db.flush()
    n = db.scalar(select(func.count(ProctorEvent.id)).where(
        ProctorEvent.attempt_id == att.id, ProctorEvent.tallied.is_(True), ProctorEvent.category == "suspected",
        ProctorEvent.review == "dismissed")) or 0
    att.counters = {**(att.counters or {}), "overlay_dismissed": n}


def camera_total(att: AssessmentAttempt) -> int:
    return sum((att.counters or {}).get(k, 0) for k in CAMERA_COUNTERS)


def _tally(db: Session, a: Assessment, att: AssessmentAttempt, ev: ProctorEvent, key: str, at: datetime,
           act: bool, quiet: bool = False) -> None:
    """Add one incident to its own counter once, tell the trainer, and warn the person where that is configured.
    None of this touches the page-switch count, and a face detection can never end an attempt.
    quiet: the same incident also counts as a page switch, which has its own message; only the limit applies here."""
    if ev.tallied:
        return
    if key == "overlay":
        over = xs.overlay(xs.of(a)["security"])
        if over["mode"] == "off" or _too_short(a, ev, at):
            return
    if key == "overlay" and db.scalar(select(ProctorEvent.id).where(
            ProctorEvent.attempt_id == att.id, ProctorEvent.id != ev.id, ProctorEvent.tallied.is_(True),
            ProctorEvent.category == "suspected",
            ProctorEvent.started_at >= ev.started_at - timedelta(milliseconds=OVERLAY_SAME_MS),
            ProctorEvent.started_at <= ev.started_at + timedelta(milliseconds=OVERLAY_SAME_MS)).limit(1)):
        return
    s = xs.of(a)
    sec, cam = s["security"], s["camera"]
    ev.tallied = True
    n = _bump(att, key)
    if key == "overlay":
        _overlay(db, a, att, ev, at, act, quiet, over)
        return
    db.flush()
    limit = cam["max_warnings"] if key in CAMERA_COUNTERS else None
    total = camera_total(att) if limit else 0
    _changed(db, a.id, att.user_id, "violation", group=key, name=att.user.full_name, number=n, limit=limit,
             label=KIND_LABEL[ev.kind], alert=xs.alerts(sec) and key != "network",
             limit_reached=bool(limit and total >= limit))
    if not act or not xs.warns(sec) or key not in MESSAGE:
        return
    if key == "camera" and cam["action"] == "automatic" and limit and n >= limit:
        finish(db, a, att.id, "camera_limit", at, event=ev,
               note=f"The camera stopped {n} time{'s' if n != 1 else ''} (limit {limit}).")
        return
    again = db.scalar(select(ProctorAction.id).where(
        ProctorAction.attempt_id == att.id, ProctorAction.reason == MESSAGE[key], ProctorAction.actor_id.is_(None),
        ProctorAction.created_at > at - timedelta(seconds=WARN_AGAIN_S)).limit(1))
    if again is None:
        warn(db, a, att, None, MESSAGE[key], at, event=ev)


def _too_short(a: Assessment, ev: ProctorEvent, at: datetime) -> bool:
    """Shorter than the trainer's grace time (a notification, the volume panel): kept in the history, not counted.
    One that is still open is looked at again with the next report or heartbeat."""
    grace = xs.of(a)["security"]["overlay_grace_s"] * 1000
    return bool(grace) and _ms(ev.started_at, ev.returned_at or at) < grace


def _overlay(db: Session, a: Assessment, att: AssessmentAttempt, ev: ProctorEvent, at: datetime, act: bool,
             quiet: bool, over: dict) -> None:
    """One more suspected overlay: warning, final warning, and at the limit the end (strict) or the trainer's decision."""
    n, limit = overlays(att), over["limit"]
    ev.number = n
    db.flush()
    _changed(db, a.id, att.user_id, "violation", group="overlay", name=att.user.full_name, number=n, limit=limit,
             label=KIND_LABEL[ev.kind], alert=over["alerts"], limit_reached=bool(limit and n >= limit))
    if not act or not over["warns"]:
        return
    if over["ends"] and n >= limit:
        finish(db, a, att.id, "overlay_limit", at, event=ev, note=f"{OVERLAY}: recorded {n} "
               f"time{'s' if n != 1 else ''} (limit {limit}). Your trainer can review this.")
        return
    if quiet:
        return
    if limit is None:
        text = MESSAGE["overlay"]
        if db.scalar(select(ProctorAction.id).where(
                ProctorAction.attempt_id == att.id, ProctorAction.reason == text, ProctorAction.actor_id.is_(None),
                ProctorAction.created_at > at - timedelta(seconds=WARN_AGAIN_S)).limit(1)) is None:
            warn(db, a, att, None, text, at, event=ev)
        return
    head = f"{OVERLAY}, {n} of {limit}. Another window or a system panel may have covered the assessment. "
    if n >= limit:
        text = head + "The limit is reached. Your trainer has been informed and decides what happens next."
    elif n == limit - 1:
        text = head + ("Final warning: if this is recorded once more, your assessment ends automatically."
                       if over["ends"] else "Final warning: if this is recorded once more, your trainer decides whether "
                                            "your assessment ends.")
    else:
        text = head + "Close other windows and stay on this page."
    warn(db, a, att, None, text, at, final=n == limit - 1, event=ev)


def _settle(db: Session, a: Assessment, att: AssessmentAttempt, ev: ProctorEvent, at: datetime, act: bool = True):
    """Decide whether the incident counts, given what is known about it now."""
    sec = xs.of(a)["security"]
    if ev.counted or ev.category == "anomaly":
        return
    if ev.kind == "page_left":
        # Reloading also fires "page left". Wait for the return: only a real absence counts.
        if ev.duration_ms is None:
            return
        if ev.duration_ms <= RELOAD_MS:
            ev.kind, ev.category = "page_reload", "anomaly"
            return
    if ev.kind in SIDE:
        _tally(db, a, att, ev, SIDE[ev.kind][1], at, act)
        return
    if ev.category == "confirmed":
        _count(db, a, att, ev, at, act)
        return
    if sec["count_focus_loss"]:                       # the trainer chose to treat it as a switch: one message only
        _tally(db, a, att, ev, "overlay", at, act, quiet=True)
        _count(db, a, att, ev, at, act and att.status == "in_progress")
    else:
        _tally(db, a, att, ev, "overlay", at, act)


def _outside(db: Session, att: AssessmentAttempt) -> None:
    db.flush()
    att.outside_ms = int(db.scalar(select(func.coalesce(func.sum(ProctorEvent.duration_ms), 0)).where(
        ProctorEvent.attempt_id == att.id, ProctorEvent.category == "confirmed")) or 0)


def _close_open(db: Session, a: Assessment, att: AssessmentAttempt, at: datetime, *, final: bool = False,
                keep: set[str] = frozenset()) -> None:
    """End incidents whose return was never reported (phone switched off, page closed, or the attempt ended)."""
    for ev in list(db.scalars(select(ProctorEvent).where(ProctorEvent.attempt_id == att.id,
                                                         ProctorEvent.returned_at.is_(None)))):
        if ev.event_uid in keep:
            continue
        ev.duration_ms = _ms(ev.started_at, at)
        if not final:
            ev.returned_at = at
        _settle(db, a, att, ev, at, act=not final)
    _outside(db, att)


def record(db: Session, a: Assessment, att: AssessmentAttempt, items: list[dict], at: datetime, *,
           late: bool = False) -> None:
    """Store browser-reported incidents on a locked attempt. Idempotent per uid; overlapping signals are merged.
    Times arrive as "milliseconds ago", so a wrong clock on the phone does not matter."""
    settings = xs.of(a)
    if settings["security"]["mode"] == "off":
        return
    if a.mode == "qr" and att.status == "in_progress" and answered_all(db, a, att.user_id):
        return                                                      # every question is answered: nothing left to guard
    floor = att.started_at
    no_overlays = xs.overlay(settings["security"])["mode"] == "off"
    touched: dict[int, ProctorEvent] = {}        # decided after the whole batch: "lost focus" may turn into "left"
    for it in items:
        kind = it["kind"]
        if kind in SIDE:
            _record_side(db, a, att, it, at, settings, late)
            continue
        if kind == "fullscreen_unavailable":
            _note_no_fullscreen(db, a, att, it["uid"], at)
            continue
        if kind not in KINDS or (kind == "fullscreen_exit" and not settings["fullscreen"]):
            continue
        if kind == "focus_lost" and no_overlays and not settings["security"]["count_focus_loss"]:
            continue
        category, rank = KINDS[kind]
        started = max(floor, at - timedelta(milliseconds=min(it["ago_ms"], 24 * 3600 * 1000)))
        duration = it.get("duration_ms")
        returned = min(at, started + timedelta(milliseconds=duration)) if duration is not None else None
        ev = db.scalar(select(ProctorEvent).where(ProctorEvent.attempt_id == att.id,
                                                  ProctorEvent.event_uid == it["uid"]))
        if ev is None:
            last = db.scalar(select(ProctorEvent).where(ProctorEvent.attempt_id == att.id,
                                                        ProctorEvent.kind.in_(KINDS))
                             .order_by(ProctorEvent.started_at.desc(), ProctorEvent.id.desc()))
            gap = timedelta(milliseconds=MERGE_MS)
            if last is not None and started <= (last.returned_at or last.started_at) + gap \
                    and (returned or started) >= last.started_at - gap:
                ev = last                                           # another signal of the same incident
        if ev is None:
            if att.status != "in_progress" and started > (att.finished_at or at):
                continue                                            # leaving after the exam is nobody's business
            ev = ProctorEvent(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, event_uid=it["uid"],
                              kind=kind, category=category, started_at=started, signals=[kind],
                              late=late or att.status != "in_progress", received_at=at)
            db.add(ev)
        else:
            if kind not in (ev.signals or []):
                ev.signals = [*(ev.signals or []), kind]
            if ev.category != "anomaly" and rank > KINDS.get(ev.kind, ("", 9))[1]:
                if ev.tallied and category == "confirmed":          # it turned out to be a real absence
                    _bump(att, "overlay", -1)
                    ev.tallied, ev.number = False, None
                ev.kind, ev.category = kind, category               # e.g. focus lost, then the page was hidden
        if returned is not None and (ev.returned_at is None or returned > ev.returned_at):
            ev.returned_at, ev.duration_ms = returned, _ms(ev.started_at, returned)
        db.flush()
        touched[ev.id] = ev
    for ev in touched.values():
        _settle(db, a, att, ev, at, act=att.status == "in_progress")
    _outside(db, att)


def _note_no_fullscreen(db: Session, a: Assessment, att: AssessmentAttempt, uid: str, at: datetime) -> None:
    """For the trainer's information, once per attempt: iPhones and some in-app browsers have no full screen."""
    if not db.scalar(select(ProctorEvent.id).where(ProctorEvent.attempt_id == att.id,
                                                   ProctorEvent.kind == "fullscreen_unavailable").limit(1)):
        db.add(ProctorEvent(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, event_uid=uid,
                            kind="fullscreen_unavailable", category="anomaly", started_at=at, returned_at=at,
                            duration_ms=0, signals=["fullscreen"], received_at=at))
        db.flush()


def answered_all(db: Session, a: Assessment, uid: int) -> bool:
    n = db.scalar(select(func.count(Submission.id)).where(Submission.assessment_id == a.id,
                                                          Submission.intern_id == uid)) or 0
    return bool(a.questions) and n >= len(a.questions)


def _record_side(db: Session, a: Assessment, att: AssessmentAttempt, it: dict, at: datetime, settings: dict,
                 late: bool) -> None:
    """An incident that runs beside an absence (smaller page, camera, faces, blocked navigation)."""
    kind, cam = it["kind"], settings["camera"]
    category, _, window = SIDE[kind]
    if kind == "viewport_reduced" and xs.overlay(settings["security"])["mode"] == "off":
        return
    if category in ("camera", "ai"):
        if not xs.camera_on(a) or (kind == "multi_face" and not cam["multi_face"]) \
                or (kind in ("no_face", "camera_obstructed") and not cam["no_face"]):
            return
    started = max(att.started_at, at - timedelta(milliseconds=min(it["ago_ms"], 24 * 3600 * 1000)))
    duration = it.get("duration_ms")
    returned = min(at, started + timedelta(milliseconds=duration)) if duration is not None else None
    ev = db.scalar(select(ProctorEvent).where(ProctorEvent.attempt_id == att.id,
                                              ProctorEvent.event_uid == it["uid"]))
    if ev is None:
        last = db.scalar(select(ProctorEvent).where(ProctorEvent.attempt_id == att.id, ProctorEvent.kind == kind)
                         .order_by(ProctorEvent.started_at.desc(), ProctorEvent.id.desc()))
        gap = timedelta(milliseconds=cam["cooldown_s"] * 1000 if window is None else window)
        if last is not None and started <= (last.returned_at or last.started_at) + gap \
                and (returned or started) >= last.started_at:
            ev = last
    if ev is None:
        if att.status != "in_progress":
            return
        ev = ProctorEvent(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, event_uid=it["uid"], kind=kind,
                          category=category, started_at=started, signals=[kind], late=late, received_at=at)
        db.add(ev)
    detail = {k: v for k, v in (it.get("detail") or {}).items() if v is not None}
    if detail:
        old = ev.details or {}
        if "faces" in old and "faces" in detail:
            detail["faces"] = max(old["faces"], detail["faces"])
        ev.details = {**old, **detail}
    if returned is not None and (ev.returned_at is None or returned > ev.returned_at):
        ev.returned_at, ev.duration_ms = returned, _ms(ev.started_at, returned)
    db.flush()
    _settle(db, a, att, ev, at, act=att.status == "in_progress")


def _silence(db: Session, a: Assessment, att: AssessmentAttempt, prev: datetime, at: datetime, back: bool) -> bool:
    """Note a gap between heartbeats once, unless the person was known to be away from the page then."""
    if db.scalar(select(ProctorEvent.id).where(
            ProctorEvent.attempt_id == att.id, ProctorEvent.category == "confirmed", ProctorEvent.started_at <= at,
            (ProctorEvent.returned_at.is_(None)) | (ProctorEvent.returned_at >= prev)).limit(1)):
        return False
    uid = f"gap-{int(prev.timestamp() * 1000)}"
    if db.scalar(select(ProctorEvent.id).where(ProctorEvent.attempt_id == att.id, ProctorEvent.event_uid == uid)):
        return False
    ev = ProctorEvent(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, event_uid=uid, kind="connection_lost",
                      category="anomaly", started_at=prev, returned_at=at if back else None, duration_ms=_ms(prev, at),
                      signals=["heartbeat"], received_at=at)
    db.add(ev)
    db.flush()
    _tally(db, a, att, ev, "network", at, False)
    return True


def _note_silence(db: Session, a: Assessment, att: AssessmentAttempt, at: datetime) -> None:
    """The attempt ends while the phone has been silent: say so in the history."""
    prev = att.last_seen_at
    if xs.of(a)["security"]["mode"] == "off" or prev is None or (at - prev).total_seconds() <= DISCONNECTED_S:
        return
    if a.mode == "qr" and answered_all(db, a, att.user_id):
        return
    _silence(db, a, att, prev, at, False)


def set_camera(db: Session, a: Assessment, att: AssessmentAttempt, state: str, faces: int | None) -> None:
    if not xs.camera_on(a) or (att.camera_state, att.camera_faces) == (state, faces):
        return
    att.camera_state, att.camera_faces = state, faces
    _changed(db, a.id, att.user_id, "camera")


def touch(db: Session, a: Assessment, att: AssessmentAttempt, at: datetime, visible: bool, keep: set[str]) -> None:
    """A heartbeat of the current tab. A long silence is noted as a connectivity anomaly, never as a violation."""
    prev = att.last_seen_at
    monitored = xs.of(a)["security"]["mode"] != "off"
    if monitored and prev and (at - prev).total_seconds() > DISCONNECTED_S:
        if _silence(db, a, att, prev, at, True):
            _changed(db, a.id, att.user_id, "reconnected")
    att.last_seen_at, att.page_state = at, "visible" if visible else "hidden"
    if monitored and keep and xs.of(a)["security"]["overlay_grace_s"]:       # still covered: longer than the grace time now?
        for ev in list(db.scalars(select(ProctorEvent).where(
                ProctorEvent.attempt_id == att.id, ProctorEvent.returned_at.is_(None), ProctorEvent.tallied.is_(False),
                ProctorEvent.category == "suspected", ProctorEvent.event_uid.in_(keep)))):
            _settle(db, a, att, ev, at, act=att.status == "in_progress")
    if monitored and visible:
        _close_open(db, a, att, at, keep=keep)


def note_second_tab(db: Session, att: AssessmentAttempt, tab: str, at: datetime) -> None:
    uid = f"tab-{tab}"[:64]
    if db.scalar(select(ProctorEvent.id).where(ProctorEvent.attempt_id == att.id, ProctorEvent.event_uid == uid)):
        return
    db.add(ProctorEvent(attempt_id=att.id, assessment_id=att.assessment_id, user_id=att.user_id, event_uid=uid,
                        kind="second_tab", category="anomaly", started_at=at, returned_at=at, duration_ms=0,
                        signals=["tab"], received_at=at))


def warn(db: Session, a: Assessment, att: AssessmentAttempt, actor: User | None, message: str | None, at: datetime, *,
         final: bool = False, event: ProctorEvent | None = None) -> ProctorAction:
    att.warnings += 1
    text = message or ("Final warning: if you leave the exam page once more, your exam will be submitted and locked."
                       if final else "You left the exam page. This was recorded. Please stay on the exam page.")
    act = ProctorAction(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, reason=text, created_at=at,
                        kind="final_warning" if final else "warning", event_id=event.id if event else None,
                        actor_id=actor.id if actor else None)
    db.add(act)
    db.flush()
    _tell(db, att, "warning")
    _changed(db, a.id, att.user_id, "warning")
    return act


def decide(db: Session, a: Assessment, att: AssessmentAttempt, action: str, reason: str | None, actor: User,
           at: datetime, request=None) -> None:
    """Record the trainer's decision. Marks and answers are never touched, so it can always be reversed."""
    new = DECISIONS[action]
    if action == "disqualify" and not (reason or "").strip():
        raise HTTPException(422, "Give a reason for the disqualification.")
    if att.status == "in_progress":
        raise HTTPException(409, "This attempt is still running. End it before deciding on the result.")
    if action == "restore" and att.decision != "disqualified":
        raise HTTPException(409, "This result is not disqualified.")
    if action != "restore" and att.decision == new:
        raise HTTPException(409, f"This result is already {new}.")
    if action in ("approve", "flag") and att.decision == "disqualified":
        raise HTTPException(409, "Restore the disqualified result first.")
    att.decision, att.decision_reason = new, (reason or "").strip()[:500] or None
    att.decided_by, att.decided_at = actor.id, at
    kind = "restored" if action == "restore" else new
    db.add(ProctorAction(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id, kind=kind,
                         reason=att.decision_reason, actor_id=actor.id, created_at=at))
    audit(db, actor, f"assessment.{kind}", f"{kind.title()} the result of {att.user.full_name} in “{a.title}”"
          + (f": {att.decision_reason}" if att.decision_reason else ""), entity_type="assessment", entity_id=a.id,
          details={"attempt_id": att.id, "user_id": att.user_id}, request=request)
    _changed(db, a.id, att.user_id, "decision")
    _tell(db, att, "decision")


# --------------------------------------------------------------------------- views
def event_out(e: ProctorEvent) -> dict:
    return {"id": e.id, "uid": e.event_uid, "kind": e.kind, "label": KIND_LABEL.get(e.kind, e.kind),
            "category": e.category, "started_at": iso_utc(e.started_at), "returned_at": iso_utc(e.returned_at),
            "duration_ms": e.duration_ms, "counted": e.counted, "tallied": e.tallied, "number": e.number, "signals": e.signals,
            "late": e.late, "details": e.details, "review": e.review}


def action_out(x: ProctorAction) -> dict:
    return {"id": x.id, "kind": x.kind, "reason": x.reason, "at": iso_utc(x.created_at), "automatic": x.actor_id is None,
            "by": x.actor.full_name if x.actor else "System", "seen_at": iso_utc(x.seen_at)}


def people(db: Session, a: Assessment, ids: set[int]) -> dict[int, dict]:
    """Name, code and photo of each person (no contact details)."""
    from .uploads import upload_url
    out = {}
    for u, code, photo, icode, iphoto in db.execute(
            select(User, Employee.employee_code, Employee.photo_path, InternProfile.intern_code,
                   InternProfile.photo_path)
            .outerjoin(Employee, Employee.user_id == User.id).outerjoin(InternProfile, InternProfile.user_id == User.id)
            .where(User.id.in_(ids or {-1}))):
        out[u.id] = {"user_id": u.id, "full_name": u.full_name, "username": u.username, "role": u.role,
                     "code": code or icode or u.username, "photo_url": upload_url(photo or iphoto)}
    return out


def rows(db: Session, a: Assessment, at: datetime, *, ended: bool) -> list[dict]:
    """One row per assigned or participating person: the single source for the dashboard, results and reports."""
    attempts = {x.user_id: x for x in db.scalars(select(AssessmentAttempt).where(
        AssessmentAttempt.assessment_id == a.id).options(selectinload(AssessmentAttempt.ender),
                                                         selectinload(AssessmentAttempt.decider)))}
    subs = {uid: (int(n), int(c or 0), first, last) for uid, n, c, first, last in db.execute(
        select(Submission.intern_id, func.count(Submission.id),
               func.sum(sess.correct_case()), func.min(Submission.submitted_at), func.max(Submission.submitted_at))
        .where(Submission.assessment_id == a.id).group_by(Submission.intern_id))}
    saved = dict(db.execute(select(AttemptAnswer.attempt_id, func.count(AttemptAnswer.id))
                            .where(AttemptAnswer.attempt_id.in_([x.id for x in attempts.values()] or [-1]),
                                   AttemptAnswer.option_id.is_not(None)).group_by(AttemptAnswer.attempt_id)).all())
    latest, anomalies, away = {}, defaultdict(int), {}
    for e in db.scalars(select(ProctorEvent).where(ProctorEvent.assessment_id == a.id).order_by(ProctorEvent.id)):
        if e.category == "anomaly":
            anomalies[e.attempt_id] += 1
        else:
            latest[e.attempt_id] = e
            if e.returned_at is None and e.category == "confirmed":
                away[e.attempt_id] = e
    listed = {p.user_id: p for p in db.scalars(select(AssessmentParticipant)
                                               .where(AssessmentParticipant.assessment_id == a.id))}
    camera = xs.camera_on(a)
    cam = xs.of(a)["camera"]
    assigned = sess.assigned_ids(db, a)
    everyone = people(db, a, assigned | set(attempts) | set(subs))
    sec = xs.of(a)["security"]
    over = xs.overlay(sec)
    total = len(a.questions)
    online = hub.online()
    out = []
    for uid, p in everyone.items():
        att = attempts.get(uid)
        n, c, first, last = subs.get(uid, (0, 0, None, None))
        running = att is not None and att.status == "in_progress" and not ended
        answered = saved.get(att.id, 0) if running and a.mode == "mobile" else n
        count = att.switch_count if att else 0
        limit_hit = bool(sec["limit"] and count >= sec["limit"] and sec["mode"] != "off")
        seen_over = overlays(att) if att else 0
        over_hit = bool(over["limit"] and seen_over >= over["limit"])
        seen = att.last_seen_at if att else None
        if att is None and n == 0:
            status = "absent" if ended else "not_joined"
        elif att is not None and att.status == "terminated":
            status = "terminated_auto" if att.end_reason in AUTO_ENDED else "terminated_manual"
        elif att is not None and att.end_reason == "left_early":
            status = "left"
        elif running and a.mode == "qr" and n >= total:
            status = "completed"
        elif running and att.id in away:
            status = "away"
        elif running and sec["mode"] != "off" and (seen is None or (at - seen).total_seconds() > DISCONNECTED_S):
            status = "disconnected"
        elif running or (att is None and not ended and n < total):
            status = "writing"
        else:
            status = "completed"
        decision = att.decision if att else "none"
        counts = {k: (att.counters or {}).get(k, 0) if att else 0 for k in COUNTERS}
        p_row = listed.get(uid)
        exempt = bool(p_row and p_row.camera_exempt)
        watching = camera and running and not exempt
        cam_state = (att.camera_state or ("starting" if a.mode == "mobile" else "scanning")) if watching else None
        cam_hit = bool(camera and cam["max_warnings"] and att and camera_total(att) >= cam["max_warnings"])
        colour = ("red" if status.startswith("terminated") or limit_hit or over_hit or cam_hit or decision == "disqualified" else
                  "grey" if status in ("not_joined", "absent", "disconnected")
                  or cam_state in ("denied", "unavailable") else
                  "yellow" if status in ("away", "left") or cam_state == "interrupted"
                  or (att and (count or att.warnings or anomalies.get(att.id) or any(counts.values()))) else "green")
        done = not running and (att is not None or n > 0)
        res = None
        if done:
            res = ({k: getattr(att, k) for k in ("correct", "incorrect", "unanswered", "marks", "max_marks",
                                                 "percentage", "passed")}
                   if a.mode == "mobile" and att and att.marks is not None else score(a, c, n))
        start = att.started_at if att else first
        finish_at = (att.finished_at if att and att.finished_at else last) if done else None
        ev = latest.get(att.id) if att else None
        out.append({
            **p, "assigned": uid in assigned, "attempt_id": att.id if att else None, "status": status,
            "colour": colour, "online": uid in online or bool(running and seen and
                                                              (at - seen).total_seconds() <= DISCONNECTED_S),
            "answered": answered, "total": total, "progress_pct": round(100 * answered / total) if total else 0,
            "switches": count, "outside_ms": att.outside_ms if att else 0, "warnings": att.warnings if att else 0,
            "anomalies": anomalies.get(att.id, 0) if att else 0,
            "overlay": {"count": seen_over, "limit": over["limit"], "limit_reached": over_hit,
                        "dismissed": counts["overlay"] - seen_over, "mode": over["mode"]},
            "counters": counts, "camera_warnings": sum(counts[k] for k in CAMERA_COUNTERS),
            "camera": {"state": cam_state, "faces": att.camera_faces if watching else None, "exempt": exempt,
                       "limit_reached": cam_hit} if camera else None,
            "via": (p_row.via or []) if p_row else [],
            # Chose "Not now": kept when the person joins after all, beside the time they really joined.
            "released": {"at": iso_utc(p_row.released_at), "reason": p_row.release_reason,
                         "joined_at": iso_utc(att.started_at) if att else None}
            if p_row and p_row.released_at else None,
            "latest_violation": event_out(ev) if ev else None, "limit_reached": limit_hit,
            "started_at": iso_utc(start), "finished_at": iso_utc(finish_at),
            "deadline_at": iso_ms(att.deadline_at) if running and att.deadline_at else None,
            "time_taken_s": _ms(start, finish_at) // 1000 if start and finish_at else None,
            "end_reason": att.end_reason if att else None,
            "end_label": END_LABEL.get(att.end_reason) if att and att.end_reason else None,
            "end_note": att.end_note if att else None,
            "ended_by": att.ender.full_name if att and att.ender else None,
            "decision": decision, "decision_reason": att.decision_reason if att else None,
            "decided_by": att.decider.full_name if att and att.decider else None,
            "decided_at": iso_utc(att.decided_at) if att else None, "result": res,
            "valid": bool(res) and decision != "disqualified",
        })
    out.sort(key=lambda r: r["full_name"].lower())
    rank_rows(out)
    return out


def rank_rows(items: list[dict]) -> None:
    """Competition ranking (1, 2, 2, 4) over valid results only; disqualified results have no rank."""
    valid = sorted((r for r in items if r["valid"]), key=lambda r: -r["result"]["marks"])
    prev, rank = None, 0
    for r in items:
        r["rank"] = None
    for i, r in enumerate(valid, 1):
        if r["result"]["marks"] != prev:
            prev, rank = r["result"]["marks"], i
        r["rank"] = rank


def official(items: list[dict]) -> dict:
    """Statistics over valid results (disqualified ones are excluded everywhere)."""
    v = [r["result"] for r in items if r["valid"]]
    n = len(v)
    answered = sum(x["correct"] + x["incorrect"] for x in v)
    return {
        "valid_results": n, "disqualified": sum(r["decision"] == "disqualified" for r in items),
        "flagged": sum(r["decision"] == "flagged" for r in items),
        "average_marks": round(sum(x["marks"] for x in v) / n, 2) if n else None,
        "average_pct": round(sum(x["percentage"] for x in v) / n, 1) if n else None,
        "accuracy_pct": round(100 * sum(x["correct"] for x in v) / answered, 1) if answered else None,
        "highest": max((x["marks"] for x in v), default=None), "lowest": min((x["marks"] for x in v), default=None),
        "max_marks": v[0]["max_marks"] if v else None,
        "passed": sum(bool(x["passed"]) for x in v), "failed": sum(not x["passed"] for x in v),
    }


def totals(items: list[dict]) -> dict:
    st = [r["status"] for r in items]
    return {
        "assigned": sum(r["assigned"] for r in items), "joined": sum(s not in ("not_joined", "absent") for s in st),
        "writing": sum(s in ("writing", "away") for s in st), "not_joined": st.count("not_joined"),
        "absent": st.count("absent"), "completed": st.count("completed"), "disconnected": st.count("disconnected"),
        "away": st.count("away"), "with_violations": sum(
            r["switches"] > 0 or any(v for k, v in r["counters"].items() if k != "network") for r in items),
        "auto_terminated": st.count("terminated_auto"), "manually_terminated": st.count("terminated_manual"),
        "total_switches": sum(r["switches"] for r in items), "left": st.count("left"),
        "terminated": sum(s.startswith("terminated") for s in st),
        "disqualified": sum(r["decision"] == "disqualified" for r in items),
        "counters": {k: sum(r["counters"][k] for r in items) for k in COUNTERS},
        "joined_late": sum(bool(r["released"] and r["released"]["joined_at"]) for r in items),
    }

