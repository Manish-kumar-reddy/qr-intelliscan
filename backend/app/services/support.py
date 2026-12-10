"""Support tickets: classification, routing, access rules, status transitions and incident grouping.

Routing (suggested automatically, administrators can override):
  employee details, attendance corrections, accounts   -> Admin
  assessments                                           -> the responsible trainer (creator of the assessment)
  meeting-room bookings                                 -> Admin
  bugs, server / database errors, integrations          -> Technical Support (Admin when no such user exists)
  general usage questions                               -> AI Support Assistant first, then Admin if unresolved
"""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    Assessment, ErrorEvent, Incident, IncidentNote, SupportTicket, TicketMessage, User, utcnow,
)
from . import help_kb, notify, sanitize

PRIORITIES = ("low", "normal", "high", "critical")
TEAMS = ("admin", "trainer", "technical", "ai")
OPEN_STATES = ("open", "assigned", "in_progress", "waiting_user", "reopened")

_RULES: list[tuple[str, str, str, tuple[str, ...]]] = [
    # (category, module, team, keywords)  - first match wins, order matters
    ("technical", "backend", "technical", ("bug", "crash", "500", "server error", "internal error", "something went "
     "wrong", "blank page", "white screen", "not loading", "database", "exception", "stack trace", "502", "503",
     "504", "timed out", "timeout", "keeps failing", "broken", "error message")),
    ("integration", "google", "technical", ("google sheet", "google form", "service account", "sheets api",
     "spreadsheet import")),
    ("integration", "ai", "technical", ("gemini", "ai is not", "ai not", "ai failed", "quota", "question generation")),
    ("account", "login", "admin", ("password", "log in", "login", "sign in", "signin", "locked out", "temporary "
     "password", "account", "username", "deactivated")),
    ("assessment", "assessments", "trainer", ("assessment", "quiz", "exam", "test score", "marks", "my score",
     "question", "answer", "timer", "time up", "countdown", "results")),
    ("booking", "rooms", "admin", ("room", "booking", "booked", "meeting", "reservation")),
    ("attendance", "attendance", "admin", ("attendance", "check in", "check-in", "checked in", "geofence", "gps",
     "location", "window", "absent", "present", "partial")),
    ("employee_details", "employees", "admin", ("my name", "designation", "department", "employee id", "id card",
     "photo", "phone number", "details are wrong", "profile", "branch")),
    ("feature", "general", "admin", ("feature", "suggest", "would be nice", "could you add", "please add",
     "improvement")),
]
# Which part of the app a technical report is about (used when the rule only says "something is broken").
_MODULE_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("qr", ("qr", "scan", "scanner", "camera")), ("attendance", ("attendance", "check in", "check-in", "geofence")),
    ("gps", ("gps", "location")), ("assessments", ("assessment", "quiz", "exam", "question")),
    ("timers", ("timer", "countdown")), ("rooms", ("room", "booking")), ("login", ("login", "log in", "sign in")),
    ("onboarding", ("onboarding", "import", "collect", "submission")), ("google", ("google",)),
    ("id_cards", ("id card",)), ("ai", ("gemini", " ai ")), ("reports", ("report",)),
    ("employees", ("employee",)), ("database", ("database",)),
]


def module_from_text(low: str) -> str | None:
    for mod, words in _MODULE_WORDS:
        if any(w in f" {low} " for w in words):
            return mod if mod in help_kb.MODULE_LABELS else None
    return None


_URGENT = re.compile(r"(?i)\b(nobody|no one|everyone|all (users|students|employees)|whole (class|office)|"
                     r"server (is )?down|data (loss|lost)|cannot access anything|security|breach|leak)\b")
_HIGH = re.compile(r"(?i)\b(urgent|asap|exam (is )?(now|today)|cannot (log|sign) in|blocked|deadline)\b")


def classify(text: str, *, hint_module: str | None = None, hint_category: str | None = None) -> dict:
    low = (text or "").lower()
    category, module, team, reason = "general", "general", "ai", "General usage question"
    if hint_category in help_kb.CATEGORIES and hint_category != "general":
        for c, m, t, _ in _RULES:
            if c == hint_category:
                category, module, team, reason = c, m, t, f"Chosen category: {help_kb.CATEGORIES[c]}"
                break
        else:
            category, module, team, reason = hint_category, hint_module or "general", "admin", "Chosen category"
    else:
        for c, m, t, kws in _RULES:
            hit = next((k for k in kws if k in low), None)
            if hit:
                category, module, team, reason = c, m, t, f"Mentions “{hit}”"
                break
    if hint_module and hint_module in help_kb.MODULE_LABELS and module in ("general", "backend"):
        module = hint_module
    elif module in ("general", "backend") and category in ("technical", "general"):
        module = module_from_text(low) or module
    priority = "critical" if _URGENT.search(text or "") and team == "technical" else \
        "high" if _URGENT.search(text or "") or _HIGH.search(text or "") else "normal"
    if category == "feature":
        priority = "low"
    return {"category": category, "module": module, "team": team, "priority": priority, "reason": reason}


def _load(db: Session, role: str) -> list[tuple[User, int]]:
    users = list(db.scalars(select(User).where(User.role == role, User.is_active.is_(True)).order_by(User.id)))
    if not users:
        return []
    counts = dict(db.execute(select(SupportTicket.assignee_id, func.count(SupportTicket.id))
                             .where(SupportTicket.status.in_(OPEN_STATES),
                                    SupportTicket.assignee_id.in_([u.id for u in users]))
                             .group_by(SupportTicket.assignee_id)).all())
    return sorted(((u, counts.get(u.id, 0)) for u in users), key=lambda x: (x[1], x[0].id))


def responsible_trainer(db: Session, assessment_id: int | None, text: str) -> tuple[User | None, Assessment | None]:
    a = db.get(Assessment, assessment_id) if assessment_id else None
    if a is None and text:                       # an assessment named in the complaint
        low = text.lower()
        for cand in db.scalars(select(Assessment).where(Assessment.status != "draft")
                               .order_by(Assessment.id.desc()).limit(200)):
            if len(cand.title) >= 4 and cand.title.lower() in low:
                a = cand
                break
    if a is None:
        return None, None
    u = db.get(User, a.created_by)
    if u and u.is_active and u.role in ("trainer", "admin"):
        return u, a
    return None, a


def route(db: Session, cls: dict, text: str, assessment_id: int | None = None) -> dict:
    """Pick the responsible person for a classified ticket."""
    team, who, why = cls["team"], None, cls["reason"]
    assessment = None
    if team == "trainer":
        who, assessment = responsible_trainer(db, assessment_id, text)
        if who:
            why += f"; assessment “{assessment.title}” → its trainer"
        else:
            team = "admin"
            why += "; no assessment identified → Admin forwards it to the trainer"
    if team == "technical":
        tech = _load(db, "tech_support")
        if tech:
            who = tech[0][0]
            why += "; technical → Technical Support (least busy)"
        else:
            adm = _load(db, "admin")
            who = adm[0][0] if adm else None
            why += "; technical → Admin (no Technical Support user exists)"
    elif team == "admin":
        adm = _load(db, "admin")
        who = adm[0][0] if adm else None
        why += "; → Admin (least busy)"
    elif team == "ai":
        why += "; answered by the AI Support Assistant first"
    return {"team": team, "assignee": who, "reason": why[:300], "assessment": assessment}


# --------------------------------------------------------------------------- access
def is_manager(user: User, t: SupportTicket) -> bool:
    """Can act as support staff on this ticket (reply as staff, internal notes, status changes)."""
    if user.role == "admin":
        return True
    if t.assignee_id == user.id:
        return True
    return user.role == "tech_support" and t.team == "technical"


def can_view(user: User, t: SupportTicket) -> bool:
    return t.requester_id == user.id or is_manager(user, t)


def visible_tickets_stmt(user: User, scope: str):
    stmt = select(SupportTicket)
    if scope == "mine" or user.role in ("employee", "student"):
        return stmt.where(SupportTicket.requester_id == user.id)
    if user.role == "admin":
        return stmt
    if user.role == "tech_support":
        return stmt.where((SupportTicket.team == "technical") | (SupportTicket.assignee_id == user.id) |
                          (SupportTicket.requester_id == user.id))
    return stmt.where((SupportTicket.assignee_id == user.id) | (SupportTicket.requester_id == user.id))  # trainer


# --------------------------------------------------------------------------- status
STAFF_TRANSITIONS = {
    "open": {"assigned", "in_progress", "waiting_user", "resolved", "closed"},
    "assigned": {"in_progress", "waiting_user", "resolved", "closed", "open"},
    "in_progress": {"waiting_user", "resolved", "closed", "assigned"},
    "waiting_user": {"in_progress", "resolved", "closed"},
    "reopened": {"assigned", "in_progress", "waiting_user", "resolved", "closed"},
    "resolved": {"closed", "reopened", "in_progress"},
    "closed": {"reopened"},
}
LABEL = {"open": "Open", "assigned": "Assigned", "in_progress": "In progress", "waiting_user": "Waiting for user",
         "resolved": "Resolved", "closed": "Closed", "reopened": "Reopened"}


def set_status(db: Session, t: SupportTicket, new: str, actor: User | None, note: str | None = None, *,
               as_requester: bool = False) -> None:
    old = t.status
    if new == old:
        return
    if as_requester:
        allowed = {"resolved": {"closed", "reopened"}, "closed": {"reopened"}}.get(old, set())
        if new not in allowed:
            raise HTTPException(409, f"You cannot change a {LABEL[old].lower()} ticket to {LABEL[new].lower()}.")
        if new == "reopened" and t.closed_at and utcnow() - t.closed_at > timedelta(days=30):
            raise HTTPException(409, "This ticket was closed more than 30 days ago. Raise a new ticket instead.")
    elif new not in STAFF_TRANSITIONS.get(old, set()):
        raise HTTPException(409, f"A {LABEL[old].lower()} ticket cannot move to {LABEL[new].lower()}.")
    now = utcnow()
    t.status, t.updated_at = new, now
    if new == "resolved":
        t.resolved_at = now
    if new == "closed":
        t.closed_at = now
        t.resolved_at = t.resolved_at or now
    if new == "reopened":
        t.reopen_count += 1
        t.resolved_at = t.closed_at = None
        t.resolution_confirmed = False if as_requester else t.resolution_confirmed
    who = actor.full_name if actor else "System"
    db.add(TicketMessage(ticket_id=t.id, author_id=actor.id if actor else None,
                         author_role=actor.role if actor else None, kind="status",
                         body=f"{who} changed the status from {LABEL[old]} to {LABEL[new]}."
                         + (f" Note: {note}" if note else "")))
    link = f"/help/tickets/{t.id}"
    if as_requester:
        notify.send(db, [t.assignee_id] if t.assignee_id else notify.admins(db), "ticket.status",
                    f"{t.number} {LABEL[new].lower()} by the requester", t.subject, link, exclude=actor.id)
    elif t.requester_id:
        kind = "ticket.resolved" if new == "resolved" else "ticket.info_needed" if new == "waiting_user" \
            else "ticket.status"
        title = {"resolved": f"{t.number} was resolved - please confirm", "waiting_user": f"{t.number}: more "
                 "information needed"}.get(new, f"{t.number} is now {LABEL[new].lower()}")
        notify.send(db, [t.requester_id], kind, title, note or t.subject, link,
                    exclude=actor.id if actor else None)


def assign(db: Session, t: SupportTicket, assignee: User | None, team: str, actor: User | None, reason: str) -> None:
    if assignee and not assignee.is_active:
        raise HTTPException(422, "That user is deactivated.")
    if assignee and assignee.role not in ("admin", "trainer", "tech_support"):
        raise HTTPException(422, "Tickets can be assigned to administrators, trainers or Technical Support only.")
    if team == "technical" and assignee and assignee.role not in ("tech_support", "admin"):
        raise HTTPException(422, "Technical tickets go to Technical Support or an administrator.")
    t.team, t.assignee_id, t.updated_at = team, assignee.id if assignee else None, utcnow()
    t.routing_reason = reason[:300]
    if assignee and t.status in ("open", "reopened"):
        t.status = "assigned"
    db.add(TicketMessage(ticket_id=t.id, author_id=actor.id if actor else None,
                         author_role=actor.role if actor else None, kind="status",
                         body=f"Assigned to {assignee.full_name if assignee else 'the ' + team + ' queue'}"
                         f" ({'by ' + actor.full_name if actor else 'automatically'}): {reason}"))
    if assignee:
        notify.send(db, [assignee], "ticket.assigned", f"Ticket {t.number} assigned to you", t.subject,
                    f"/help/tickets/{t.id}", exclude=actor.id if actor else None)
    if t.requester_id and actor:
        notify.send(db, [t.requester_id], "ticket.assigned", f"{t.number} was assigned",
                    f"{assignee.full_name if assignee else team} is handling your request.",
                    f"/help/tickets/{t.id}", exclude=actor.id)


# --------------------------------------------------------------------------- incident grouping
def link_incident(db: Session, t: SupportTicket) -> Incident | None:
    """Attach a technical ticket to the incident it reports, instead of treating each report as a new problem:
    1) the request id in its diagnostics belongs to a recorded error; 2) an unresolved incident in the same module
    was seen in the last 24 h; 3) two or more reports from different people in 2 h form a user-reported incident."""
    if t.team != "technical" or t.incident_id:
        return t.incident
    rid = (t.diagnostics or {}).get("request_id")
    inc = None
    if rid:
        ev = db.scalar(select(ErrorEvent).where(ErrorEvent.request_id == str(rid)[:40],
                                                ErrorEvent.incident_id.is_not(None)))
        inc = db.get(Incident, ev.incident_id) if ev else None
    if inc is None:
        inc = db.scalar(select(Incident).where(Incident.module == t.module,
                                               Incident.status.not_in(("resolved", "closed")),
                                               Incident.last_seen >= utcnow() - timedelta(hours=24))
                        .order_by(Incident.last_seen.desc()))
    if inc is None:
        others = list(db.scalars(select(SupportTicket).where(
            SupportTicket.team == "technical", SupportTicket.module == t.module, SupportTicket.id != t.id,
            SupportTicket.incident_id.is_(None), SupportTicket.status.in_(OPEN_STATES),
            SupportTicket.created_at >= utcnow() - timedelta(hours=2))))
        if any(o.requester_id != t.requester_id for o in others):
            inc = Incident(number="pending", fingerprint=None, title=f"User reports · {t.module} · {t.subject[:90]}",
                           category="user_reported", module=t.module, severity="high", source="user",
                           occurrences=0, first_seen=min(o.created_at for o in others), last_seen=utcnow())
            db.add(inc)
            db.flush()
            inc.number = f"INC-{inc.id:04d}"
            db.add(IncidentNote(incident_id=inc.id, kind="system", body=f"Created because {len(others) + 1} people "
                                f"reported a problem with {t.module} within 2 hours."))
            for o in others:
                o.incident_id = inc.id
            notify.send(db, notify.incident_watchers(db), "incident.created", f"New incident {inc.number}",
                        inc.title, f"/system/incidents/{inc.id}")
    if inc is not None:
        t.incident_id = inc.id
        inc.last_seen = utcnow()
        db.add(TicketMessage(ticket_id=t.id, kind="system", internal=True,
                             body=f"Grouped with incident {inc.number} ({inc.title}). The conversation stays "
                                  "separate; the fix is tracked on the incident."))
    return inc


def diagnostics_clean(raw: dict | None) -> dict | None:
    if not raw:
        return None
    keep = {k: raw.get(k) for k in ("request_id", "path", "status", "error", "error_code", "browser", "app_version",
                                     "screen", "online", "page", "recent_errors", "module") if k in raw}
    return sanitize.data(keep)
