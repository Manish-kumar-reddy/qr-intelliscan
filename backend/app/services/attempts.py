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
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from ..models import (
    Assessment, AssessmentAttempt, AttemptAnswer, Employee, InternProfile, ProctorAction, ProctorEvent,
    Question, Submission, User, new_token,
)
from ..utils import audit, iso_ms, iso_utc, now_utc
from . import assessment_sessions as sess
from . import exam_settings as xs
from .realtime import after_commit, hub

HEARTBEAT_S = 15
DISCONNECTED_S = 45              # no heartbeat for this long = shown as disconnected
RELOAD_MS = 5000                 # leaving the page and being back this fast is a reload, not a switch
MERGE_MS = 1500                  # signals this close together belong to one incident

# client kind -> (category, rank). A stronger signal upgrades the incident it belongs to.
KINDS = {"focus_lost": ("suspected", 1), "fullscreen_exit": ("confirmed", 2), "page_left": ("confirmed", 3),
         "page_hidden": ("confirmed", 4)}
KIND_LABEL = {
    "page_hidden": "Exam page hidden (tab switch, app switch, minimised or screen locked)",
    "page_left": "Left the exam page (closed, or opened another address)",
    "fullscreen_exit": "Left full screen",
    "focus_lost": "Page lost focus while still visible (suspected)",
    "page_reload": "Page reloaded",
    "connection_lost": "Connection or monitoring interrupted",
    "second_tab": "Exam opened in another tab or device",
}
END_LABEL = {
    "submitted": "Submitted by participant", "time_up": "Time ended", "assessment_ended": "Assessment ended by trainer",
    "violation_limit": "Ended automatically: page-switch limit reached", "trainer_terminated": "Ended by trainer",
}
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
    return att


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
    terminated = reason in ("violation_limit", "trainer_terminated")
    end = min(at, att.deadline_at) if reason == "time_up" and att.deadline_at else at
    _close_open(db, a, att, end, final=True)
    att.status = "terminated" if terminated else "submitted"
    att.end_reason, att.end_note, att.finished_at = reason, (note or None), end
    att.ended_by = actor.id if actor else None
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
    _changed(db, a.id, att.user_id, "violation", name=name, number=n, limit=limit, label=KIND_LABEL[ev.kind],
             alert=xs.alerts(sec), limit_reached=bool(limit and n >= limit))
    if not act or not xs.enforces(sec):
        return
    if n >= limit:
        db.flush()
        finish(db, a, att.id, "violation_limit", at, event=ev,
               note=f"The exam page was left {n} time{'s' if n != 1 else ''} (limit {limit}).")
    else:
        warn(db, a, att, None, None, at, final=n == limit - 1, event=ev)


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
    if ev.category == "confirmed" or sec["count_focus_loss"]:
        _count(db, a, att, ev, at, act)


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
    floor = att.started_at
    for it in items:
        kind = it["kind"]
        if kind not in KINDS or (kind == "fullscreen_exit" and not settings["fullscreen"]):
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
                ev.kind, ev.category = kind, category               # e.g. focus lost, then the page was hidden
        if returned is not None and (ev.returned_at is None or returned > ev.returned_at):
            ev.returned_at, ev.duration_ms = returned, _ms(ev.started_at, returned)
        db.flush()
        _settle(db, a, att, ev, at, act=att.status == "in_progress")
    _outside(db, att)


def touch(db: Session, a: Assessment, att: AssessmentAttempt, at: datetime, visible: bool, keep: set[str]) -> None:
    """A heartbeat of the current tab. A long silence is noted as a connectivity anomaly, never as a violation."""
    prev = att.last_seen_at
    monitored = xs.of(a)["security"]["mode"] != "off"
    if monitored and prev and (at - prev).total_seconds() > DISCONNECTED_S:
        explained = db.scalar(select(ProctorEvent.id).where(
            ProctorEvent.attempt_id == att.id, ProctorEvent.category == "confirmed", ProctorEvent.started_at <= at,
            (ProctorEvent.returned_at.is_(None)) | (ProctorEvent.returned_at >= prev)).limit(1))
        if explained is None:
            db.add(ProctorEvent(attempt_id=att.id, assessment_id=a.id, user_id=att.user_id,
                                event_uid=f"gap-{int(prev.timestamp() * 1000)}", kind="connection_lost",
                                category="anomaly", started_at=prev, returned_at=at, duration_ms=_ms(prev, at),
                                signals=["heartbeat"], received_at=at))
            _changed(db, a.id, att.user_id, "reconnected")
    att.last_seen_at, att.page_state = at, "visible" if visible else "hidden"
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
            "duration_ms": e.duration_ms, "counted": e.counted, "number": e.number, "signals": e.signals,
            "late": e.late}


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
    assigned = sess.assigned_ids(db, a)
    everyone = people(db, a, assigned | set(attempts) | set(subs))
    sec = xs.of(a)["security"]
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
        seen = att.last_seen_at if att else None
        if att is None and n == 0:
            status = "absent" if ended else "not_joined"
        elif att is not None and att.status == "terminated":
            status = "terminated_auto" if att.end_reason == "violation_limit" else "terminated_manual"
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
        colour = ("red" if status.startswith("terminated") or limit_hit or decision == "disqualified" else
                  "grey" if status in ("not_joined", "absent", "disconnected") else
                  "yellow" if status == "away" or (att and (count or att.warnings or anomalies.get(att.id))) else
                  "green")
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
        "away": st.count("away"), "with_violations": sum(r["switches"] > 0 for r in items),
        "auto_terminated": st.count("terminated_auto"), "manually_terminated": st.count("terminated_manual"),
        "total_switches": sum(r["switches"] for r in items),
    }

