"""Help desk API: tickets, conversations, screenshots, assignment, notifications, feedback, statistics and
browser error reports. Access is enforced here, never only in the UI:

  * employees and students see only their own tickets;
  * trainers see their own tickets and those assigned to them (assessment complaints);
  * Technical Support sees technical tickets and its own; it gets NO access to employee records, attendance
    changes, assessment answers, passwords or company administration (those endpoints require other roles);
  * administrators see everything and can override assignments.
"""
from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import APP_VERSION
from ..database import get_db
from ..models import (
    ActivityLog, Assessment, ErrorEvent, Feedback, Incident, Notification, RecoveryEvent, SupportTicket,
    TicketAttachment, TicketMessage, User, utcnow,
)
from ..security import _decode, get_current_user, require_admin, require_roles
from ..services import assistant, help_kb, monitoring, notify, ratelimit, sanitize, screenshots
from ..services import support as sv
from ..utils import audit, iso_utc

router = APIRouter(prefix="/api/support", tags=["Help desk"])
require_staff = require_roles("admin", "tech_support")


# --------------------------------------------------------------------------- output
def _person(u: User | None) -> dict | None:
    return {"id": u.id, "name": u.full_name, "role": u.role} if u else None


def ticket_out(t: SupportTicket, user: User, *, detail: bool = False) -> dict:
    mgr = sv.is_manager(user, t)
    out = {
        "id": t.id, "number": t.number, "subject": t.subject, "category": t.category,
        "category_label": help_kb.CATEGORIES.get(t.category, t.category), "module": t.module,
        "module_label": help_kb.MODULE_LABELS.get(t.module, t.module), "priority": t.priority, "status": t.status,
        "status_label": sv.LABEL.get(t.status, t.status), "team": t.team, "assignee": _person(t.assignee),
        "requester": _person(t.requester) or ({"id": None, "name": t.guest_name or "Sign-in page request",
                                               "role": "guest"}),
        "requester_role": t.requester_role, "source": t.source, "escalated": t.escalated,
        "incident": {"id": t.incident.id, "number": t.incident.number, "status": t.incident.status,
                     "fixed_version": t.incident.fixed_version} if t.incident else None,
        "created_at": iso_utc(t.created_at), "updated_at": iso_utc(t.updated_at),
        "resolved_at": iso_utc(t.resolved_at), "closed_at": iso_utc(t.closed_at), "rating": t.rating,
        "resolution_confirmed": t.resolution_confirmed, "reopen_count": t.reopen_count,
        "routing_reason": t.routing_reason if mgr else None,
    }
    if detail:
        mine = t.requester_id == user.id
        out.update({
            "description": t.description,
            "guest_contact": t.guest_contact if mgr else None,
            "diagnostics": t.diagnostics if (mgr or mine) else None,
            "rating_comment": t.rating_comment if (mgr or mine) else None,
            "messages": [{"id": m.id, "kind": m.kind, "internal": m.internal, "body": m.body,
                          "author": _person(m.author) or {"id": None, "name": "System", "role": "system"},
                          "created_at": iso_utc(m.created_at)} for m in t.messages if mgr or not m.internal],
            "attachments": [{"id": a.id, "filename": a.filename, "size": a.size, "width": a.width,
                             "height": a.height, "created_at": iso_utc(a.created_at),
                             "url": f"/api/support/attachments/{a.id}"} for a in t.attachments],
            "can": {
                "manage": mgr, "reply": mgr or mine, "internal_note": mgr, "assign": user.role == "admin",
                "take": user.role == "tech_support" and t.team == "technical" and t.assignee_id != user.id,
                "escalate": mgr and not t.escalated,
                "confirm": mine and t.status == "resolved",
                "reopen": mine and t.status in ("resolved", "closed"),
                "rate": mine and t.status in ("resolved", "closed") and t.rating is None,
                "attach": (mgr or mine) and len(t.attachments) < screenshots.MAX_PER_TICKET
                and t.status != "closed",
                "statuses": sorted(sv.STAFF_TRANSITIONS.get(t.status, set())) if mgr else [],
            },
        })
    return out


def _ticket(db: Session, tid: int, user: User) -> SupportTicket:
    t = db.get(SupportTicket, tid)
    if not t or not sv.can_view(user, t):
        raise HTTPException(404, "Ticket not found.")          # same answer for "not yours": no enumeration
    return t


# --------------------------------------------------------------------------- reference data
@router.get("/meta", summary="Ticket categories, modules, statuses (and staff for administrators)")
def meta(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    out = {"categories": help_kb.CATEGORIES, "modules": help_kb.MODULE_LABELS, "priorities": sv.PRIORITIES,
           "statuses": sv.LABEL, "teams": {"admin": "Admin", "trainer": "Trainer", "technical": "Technical Support",
                                           "ai": "AI Support Assistant"},
           "has_tech_support": bool(notify.tech_support(db)), "version": APP_VERSION}
    if user.role in ("admin", "tech_support", "trainer"):
        out["my_assessments"] = [{"id": a.id, "title": a.title} for a in db.scalars(
            select(Assessment).where(Assessment.status != "draft").order_by(Assessment.id.desc()).limit(50))] \
            if user.role != "trainer" else []
    if user.role in ("student",):
        out["my_assessments"] = [{"id": a.id, "title": a.title} for a in db.scalars(
            select(Assessment).where(Assessment.status != "draft").order_by(Assessment.id.desc()).limit(30))]
    if user.role == "admin":
        load = dict(db.execute(select(SupportTicket.assignee_id, func.count(SupportTicket.id))
                               .where(SupportTicket.status.in_(sv.OPEN_STATES))
                               .group_by(SupportTicket.assignee_id)).all())
        out["staff"] = [{**_person(u), "open_tickets": load.get(u.id, 0)} for u in db.scalars(
            select(User).where(User.role.in_(("admin", "trainer", "tech_support")), User.is_active.is_(True))
            .order_by(User.role, User.full_name))]
    return out


@router.post("/classify", summary="Suggest category, module, priority and the responsible person")
def classify_preview(body: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    text = f"{str(body.get('subject', ''))[:200]} {str(body.get('description', ''))[:4000]}"
    cls = sv.classify(text, hint_module=body.get("module"), hint_category=body.get("category"))
    r = sv.route(db, cls, text, body.get("related_assessment_id"))
    return {**cls, "team": r["team"], "assignee": _person(r["assignee"]) if user.role == "admin" else
            ({"name": r["assignee"].full_name, "role": r["assignee"].role} if r["assignee"] else None),
            "reason": r["reason"], "category_label": help_kb.CATEGORIES.get(cls["category"]),
            "module_label": help_kb.MODULE_LABELS.get(cls["module"])}


# --------------------------------------------------------------------------- tickets
class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=5, max_length=5000)
    category: str | None = Field(None, max_length=32)
    module: str | None = Field(None, max_length=32)
    priority: Literal["low", "normal", "high", "critical"] | None = None
    related_assessment_id: int | None = None
    diagnostics: dict | None = None
    source: Literal["app", "assistant"] = "app"
    client_token: str | None = Field(None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def _new_ticket(db: Session, *, subject: str, description: str, requester: User | None, cls: dict, routed: dict,
                priority: str, source: str, diagnostics: dict | None, client_token: str | None = None,
                guest: tuple[str, str] | None = None) -> SupportTicket:
    t = SupportTicket(number="pending", requester_id=requester.id if requester else None,
                      requester_role=requester.role if requester else "guest",
                      guest_name=guest[0] if guest else None, guest_contact=guest[1] if guest else None,
                      subject=sanitize.credentials(subject, 160), description=sanitize.credentials(description),
                      category=cls["category"], module=cls["module"], priority=priority, status="open",
                      team=routed["team"], routing_reason=routed["reason"], source=source,
                      related_assessment_id=routed["assessment"].id if routed.get("assessment") else None,
                      diagnostics=sv.diagnostics_clean(diagnostics), client_token=client_token)
    db.add(t)
    db.flush()
    t.number = f"TKT-{t.id:05d}"
    if routed["assignee"]:
        t.assignee_id = routed["assignee"].id
        t.status = "assigned"
        db.add(TicketMessage(ticket_id=t.id, kind="status", body=f"Assigned automatically to "
                             f"{routed['assignee'].full_name} ({routed['reason']})."))
        notify.send(db, [routed["assignee"]], "ticket.assigned", f"New ticket {t.number} assigned to you",
                    t.subject, f"/help/tickets/{t.id}", exclude=requester.id if requester else None)
    elif routed["team"] != "ai":
        notify.send(db, notify.technical_staff(db) if routed["team"] == "technical" else notify.admins(db),
                    "ticket.created", f"New ticket {t.number}", t.subject, f"/help/tickets/{t.id}")
    if requester:
        notify.send(db, [requester], "ticket.created", f"Ticket {t.number} received", "We will reply here. "
                    "You can add screenshots or more details at any time.", f"/help/tickets/{t.id}")
    if t.priority == "critical":
        notify.send(db, notify.incident_watchers(db), "ticket.critical", f"Critical ticket {t.number}", t.subject,
                    f"/help/tickets/{t.id}", exclude=t.assignee_id)
    return t


@router.post("/tickets", status_code=201, summary="Raise a support ticket (idempotent with client_token)")
def create_ticket(body: TicketIn, request: Request, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    if body.client_token:                                  # double-click / retry: return the same ticket
        old = db.scalar(select(SupportTicket).where(SupportTicket.requester_id == user.id,
                                                    SupportTicket.client_token == body.client_token))
        if old:
            return ticket_out(old, user, detail=True)
    ratelimit.ticket_limit.hit(f"user:{user.id}")
    if body.category and body.category not in help_kb.CATEGORIES:
        raise HTTPException(422, "Unknown category.")
    if body.module and body.module not in help_kb.MODULE_LABELS:
        raise HTTPException(422, "Unknown module.")
    text = f"{body.subject}\n{body.description}"
    cls = sv.classify(text, hint_module=body.module, hint_category=body.category)
    routed = sv.route(db, cls, text, body.related_assessment_id)
    priority = body.priority or cls["priority"]
    if priority == "critical" and user.role in ("student", "employee") and cls["team"] != "technical":
        priority = "high"                                 # critical is reserved for outages / technical incidents
    diag = dict(body.diagnostics or {})
    diag.setdefault("app_version", APP_VERSION)
    try:
        t = _new_ticket(db, subject=body.subject, description=body.description, requester=user, cls=cls,
                        routed=routed, priority=priority, source=body.source, diagnostics=diag,
                        client_token=body.client_token)
        sv.link_incident(db, t)
        if routed["team"] == "ai":
            _assistant_first_answer(db, t, user)
        audit(db, user, "ticket.created", f"Raised ticket {t.number} ({cls['category']})", entity_type="ticket",
              entity_id=t.id, request=request)
        db.commit()
    except IntegrityError:                                # a parallel request with the same client_token won
        db.rollback()
        old = db.scalar(select(SupportTicket).where(SupportTicket.requester_id == user.id,
                                                    SupportTicket.client_token == body.client_token))
        if old:
            return ticket_out(old, user, detail=True)
        raise
    db.refresh(t)
    return ticket_out(t, user, detail=True)


def _assistant_first_answer(db: Session, t: SupportTicket, user: User) -> None:
    """General questions: the assistant answers on the ticket first; an unresolved question goes to an admin."""
    reply = assistant.answer([{"role": "user", "content": f"{t.subject}\n{t.description}"}], user.role,
                             use_ai=True)
    steps = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(reply["steps"]))
    src = {"gemini": f"AI Support Assistant (Gemini {reply['model']})",
           "ollama": f"AI Support Assistant (local AI {reply['model']})"}.get(
        reply["source"], "AI Support Assistant (built-in guides)")
    db.add(TicketMessage(ticket_id=t.id, kind="message", author_role="assistant",
                         body=f"{src}:\n{reply['explanation']}\n{steps}\n\nDid this solve it? If not, press "
                              "“Still need help” and an administrator will take over."))
    t.status = "waiting_user"


@router.get("/tickets", summary="Tickets visible to me (scope=mine for only my own)")
def list_tickets(scope: Literal["mine", "all"] = "all", status: str | None = None, category: str | None = None,
                 team: str | None = None, priority: str | None = None, assignee_id: int | None = None,
                 incident_id: int | None = None, q: str | None = Query(None, max_length=80),
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = sv.visible_tickets_stmt(user, scope)
    if status == "active":
        stmt = stmt.where(SupportTicket.status.in_(sv.OPEN_STATES))
    elif status:
        stmt = stmt.where(SupportTicket.status == status)
    for col, val in ((SupportTicket.category, category), (SupportTicket.team, team),
                     (SupportTicket.priority, priority), (SupportTicket.assignee_id, assignee_id),
                     (SupportTicket.incident_id, incident_id)):
        if val is not None and val != "":
            stmt = stmt.where(col == val)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(SupportTicket.subject.ilike(like), SupportTicket.number.ilike(like),
                              SupportTicket.description.ilike(like)))
    rows = db.scalars(stmt.order_by(SupportTicket.updated_at.desc()).limit(500))
    return [ticket_out(t, user) for t in rows]


@router.get("/tickets/{tid}", summary="Ticket with its conversation")
def get_ticket(tid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return ticket_out(_ticket(db, tid, user), user, detail=True)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    internal: bool = False


@router.post("/tickets/{tid}/messages", status_code=201, summary="Reply (or add a private note as staff)")
def add_message(tid: int, body: MessageIn, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    mgr, mine = sv.is_manager(user, t), t.requester_id == user.id
    if body.internal and not mgr:
        raise HTTPException(403, "Only support staff can add private notes.")
    if t.status == "closed" and not mgr:
        raise HTTPException(409, "This ticket is closed. Reopen it to continue the conversation.")
    db.add(TicketMessage(ticket_id=t.id, author_id=user.id, author_role=user.role, internal=body.internal,
                         body=sanitize.credentials(body.body)))
    t.updated_at = utcnow()
    link = f"/help/tickets/{t.id}"
    if body.internal:
        pass
    elif mgr and not mine:
        t.first_response_at = t.first_response_at or utcnow()
        if t.status in ("open", "assigned", "reopened"):
            t.status = "in_progress"
        notify.send(db, [t.requester_id], "ticket.reply", f"Support replied on {t.number}", body.body[:200], link)
    else:                                                 # the requester replied
        if t.team == "ai":                                # the assistant's answer did not solve it
            cls = {"team": "admin", "reason": "General question not solved by the assistant"}
            routed = sv.route(db, cls, t.description)
            sv.assign(db, t, routed["assignee"], "admin", None, routed["reason"])
            if t.status == "waiting_user":
                t.status = "assigned" if t.assignee_id else "open"
        elif t.status == "waiting_user":
            t.status = "in_progress"
            db.add(TicketMessage(ticket_id=t.id, kind="status", body="The requester replied; back to In progress."))
        notify.send(db, [t.assignee_id] if t.assignee_id else (notify.technical_staff(db) if t.team == "technical"
                                                                else notify.admins(db)),
                    "ticket.reply", f"{user.full_name} replied on {t.number}", body.body[:200], link,
                    exclude=user.id)
    audit(db, user, "ticket.note" if body.internal else "ticket.reply", f"{'Private note' if body.internal else 'Reply'}"
          f" on {t.number}", entity_type="ticket", entity_id=t.id, request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


@router.post("/tickets/{tid}/attachments", status_code=201, summary="Add a screenshot (PNG, JPG or WebP, 5 MB)")
async def add_attachment(tid: int, request: Request, file: UploadFile = File(...),
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if not (sv.is_manager(user, t) or t.requester_id == user.id):
        raise HTTPException(403, "Not allowed.")
    if t.status == "closed":
        raise HTTPException(409, "This ticket is closed.")
    if len(t.attachments) >= screenshots.MAX_PER_TICKET:
        raise HTTPException(409, f"A ticket can have at most {screenshots.MAX_PER_TICKET} screenshots.")
    data, ext, w, h = screenshots.clean(await file.read(screenshots.MAX_BYTES + 1))
    rel = screenshots.save(data, ext)
    name = sanitize.credentials((file.filename or f"screenshot.{ext}").rsplit("/", 1)[-1], 120)
    name = (name.rsplit(".", 1)[0][:100] or "screenshot") + f".{ext}"
    try:
        msg = TicketMessage(ticket_id=t.id, author_id=user.id, author_role=user.role, kind="system",
                            body=f"{user.full_name} added a screenshot ({w}×{h}).")
        db.add(msg)
        db.flush()
        db.add(TicketAttachment(ticket_id=t.id, message_id=msg.id, uploaded_by=user.id, path=rel, filename=name,
                                size=len(data), width=w, height=h))
        t.updated_at = utcnow()
        audit(db, user, "ticket.attachment", f"Screenshot added to {t.number}", entity_type="ticket",
              entity_id=t.id, request=request)
        db.commit()
    except Exception:
        db.rollback()
        screenshots.delete(rel)
        raise
    db.refresh(t)
    return ticket_out(t, user, detail=True)


@router.get("/attachments/{aid}", summary="A screenshot (only for people who can see the ticket)")
def get_attachment(aid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.get(TicketAttachment, aid)
    if not a or not sv.can_view(user, a.ticket):
        raise HTTPException(404, "Attachment not found.")
    return Response(screenshots.read(a.path), media_type="image/png" if a.path.endswith(".png") else "image/jpeg",
                    headers={"Cache-Control": "private, no-store", "Content-Disposition":
                             f'inline; filename="{a.filename}"'})


class StatusIn(BaseModel):
    status: Literal["open", "assigned", "in_progress", "waiting_user", "resolved", "closed", "reopened"]
    note: str | None = Field(None, max_length=1000)


@router.post("/tickets/{tid}/status", summary="Change the status (staff), or close / reopen (requester)")
def change_status(tid: int, body: StatusIn, request: Request, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    mgr = sv.is_manager(user, t)
    if not mgr and t.requester_id != user.id:
        raise HTTPException(403, "Not allowed.")
    note = sanitize.credentials(body.note, 1000) if body.note else None
    sv.set_status(db, t, body.status, user, note, as_requester=not mgr)
    if body.status == "reopened" and t.team == "technical" and t.incident and \
            t.incident.status in ("resolved", "closed"):
        t.incident.status = "reopened"
        t.incident.reopen_count += 1
        from ..models import IncidentNote
        db.add(IncidentNote(incident_id=t.incident.id, author_id=user.id, kind="status",
                            body=f"Reopened because ticket {t.number} was reopened: {note or 'problem returned'}"))
        notify.send(db, [t.incident.assignee_id] + notify.technical_staff(db), "incident.reopened",
                    f"Incident {t.incident.number} reopened", f"Ticket {t.number}: {note or t.subject}",
                    f"/system/incidents/{t.incident.id}", exclude=user.id)
    audit(db, user, "ticket.status", f"{t.number} → {body.status}", entity_type="ticket", entity_id=t.id,
          request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


class ConfirmIn(BaseModel):
    resolved: bool
    note: str | None = Field(None, max_length=1000)


@router.post("/tickets/{tid}/confirm", summary="Requester: confirm the fix (closes) or say it is not solved (reopens)")
def confirm(tid: int, body: ConfirmIn, request: Request, user: User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if t.requester_id != user.id:
        raise HTTPException(403, "Only the person who raised the ticket can confirm it.")
    if body.resolved:
        if t.status != "resolved":
            raise HTTPException(409, "Only a resolved ticket can be confirmed.")
        t.resolution_confirmed = True
        sv.set_status(db, t, "closed", user, body.note or "Confirmed as solved.", as_requester=True)
    else:
        sv.set_status(db, t, "reopened", user, body.note or "Not solved.", as_requester=True)
    audit(db, user, "ticket.confirm", f"{t.number} {'confirmed' if body.resolved else 'not solved'}",
          entity_type="ticket", entity_id=t.id, request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


class AssignIn(BaseModel):
    assignee_id: int | None = None
    team: Literal["admin", "trainer", "technical", "ai"]
    reason: str | None = Field(None, max_length=200)


@router.post("/tickets/{tid}/assign", summary="Override the assignment (administrators)")
def assign(tid: int, body: AssignIn, request: Request, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)):
    t = _ticket(db, tid, admin)
    who = db.get(User, body.assignee_id) if body.assignee_id else None
    if body.assignee_id and not who:
        raise HTTPException(404, "User not found.")
    if body.team == "trainer" and who and who.role != "trainer":
        raise HTTPException(422, "Choose a trainer for the trainer team.")
    sv.assign(db, t, who, body.team, admin, body.reason or "Changed by an administrator")
    if body.team == "technical":
        sv.link_incident(db, t)
    audit(db, admin, "ticket.assigned", f"{t.number} → {who.full_name if who else body.team}", entity_type="ticket",
          entity_id=t.id, request=request)
    db.commit()
    return ticket_out(t, admin, detail=True)


@router.post("/tickets/{tid}/take", summary="Technical Support: take a technical ticket")
def take(tid: int, request: Request, user: User = Depends(require_roles("tech_support")),
         db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if t.team != "technical":
        raise HTTPException(403, "Only technical tickets can be taken.")
    sv.assign(db, t, user, "technical", user, "Taken by Technical Support")
    audit(db, user, "ticket.assigned", f"{t.number} taken", entity_type="ticket", entity_id=t.id, request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    to_team: Literal["admin", "technical"] | None = None


@router.post("/tickets/{tid}/escalate", summary="Escalate: raise the priority and alert administrators")
def escalate(tid: int, body: EscalateIn, request: Request, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if not sv.is_manager(user, t):
        raise HTTPException(403, "Only support staff can escalate.")
    order = list(sv.PRIORITIES)
    t.priority = order[min(len(order) - 1, order.index(t.priority) + 1)]
    t.escalated, t.updated_at = True, utcnow()
    db.add(TicketMessage(ticket_id=t.id, author_id=user.id, author_role=user.role, kind="status", internal=True,
                         body=f"Escalated by {user.full_name} (priority now {t.priority}): "
                              f"{sanitize.credentials(body.reason, 500)}"))
    if body.to_team and body.to_team != t.team:
        r = sv.route(db, {"team": body.to_team, "reason": "Escalated"}, t.description)
        sv.assign(db, t, r["assignee"], body.to_team, user, r["reason"])
        if body.to_team == "technical":
            sv.link_incident(db, t)
    notify.send(db, notify.admins(db) + ([t.assignee] if t.assignee else []), "ticket.escalated",
                f"Ticket {t.number} escalated ({t.priority})", body.reason[:200], f"/help/tickets/{t.id}",
                exclude=user.id)
    audit(db, user, "ticket.escalated", f"{t.number} escalated", entity_type="ticket", entity_id=t.id,
          request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


class RatingIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(None, max_length=1000)


@router.post("/tickets/{tid}/rating", summary="Rate the support you received (1-5)")
def rate(tid: int, body: RatingIn, request: Request, user: User = Depends(get_current_user),
         db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if t.requester_id != user.id:
        raise HTTPException(403, "Only the person who raised the ticket can rate it.")
    if t.status not in ("resolved", "closed"):
        raise HTTPException(409, "You can rate a ticket once it is resolved.")
    if t.rating is not None:
        raise HTTPException(409, "You already rated this ticket.")
    t.rating, t.rating_comment = body.rating, sanitize.credentials(body.comment, 1000) if body.comment else None
    db.add(TicketMessage(ticket_id=t.id, author_id=user.id, author_role=user.role, kind="system",
                         body=f"{user.full_name} rated the support {body.rating}/5."))
    if t.assignee_id:
        notify.send(db, [t.assignee_id], "ticket.rated", f"{t.number} rated {body.rating}/5",
                    (body.comment or "")[:200] or None, f"/help/tickets/{t.id}")
    audit(db, user, "ticket.rated", f"{t.number} rated {body.rating}/5", entity_type="ticket", entity_id=t.id,
          request=request)
    db.commit()
    return ticket_out(t, user, detail=True)


class LinkIn(BaseModel):
    incident_id: int | None


@router.post("/tickets/{tid}/incident", summary="Link a ticket to an incident (or unlink)")
def link(tid: int, body: LinkIn, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if body.incident_id and not db.get(Incident, body.incident_id):
        raise HTTPException(404, "Incident not found.")
    t.incident_id = body.incident_id
    db.add(TicketMessage(ticket_id=t.id, author_id=user.id, author_role=user.role, kind="system", internal=True,
                         body=f"{'Linked to incident #' + str(body.incident_id) if body.incident_id else 'Unlinked from the incident'}"
                              f" by {user.full_name}."))
    db.commit()
    return ticket_out(t, user, detail=True)


@router.get("/tickets/{tid}/audit", summary="Audit trail of a ticket (support staff)")
def ticket_audit(tid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = _ticket(db, tid, user)
    if not sv.is_manager(user, t):
        raise HTTPException(403, "Only support staff can see the audit trail.")
    rows = db.scalars(select(ActivityLog).where(ActivityLog.entity_type == "ticket",
                                                ActivityLog.entity_id == str(t.id)).order_by(ActivityLog.id))
    return [{"at": iso_utc(a.created_at), "action": a.action, "summary": a.summary,
             "actor": a.actor.full_name if a.actor else "System", "actor_role": a.actor.role if a.actor else None}
            for a in rows]


# --------------------------------------------------------------------------- statistics & export (admin)
def _hours(a, b) -> float | None:
    return (b - a).total_seconds() / 3600 if a and b else None


@router.get("/stats", summary="Support dashboard statistics (from stored records only)")
def stats(days: int = Query(90, ge=1, le=730), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    since = utcnow() - timedelta(days=days)
    tickets = list(db.scalars(select(SupportTicket).where(SupportTicket.created_at >= since)))
    by = lambda attr: dict(sorted(((k, sum(1 for t in tickets if getattr(t, attr) == k))  # noqa: E731
                                   for k in {getattr(t, attr) for t in tickets}), key=lambda x: -x[1]))
    res_h = [h for t in tickets if (h := _hours(t.created_at, t.resolved_at)) is not None]
    first_h = [h for t in tickets if (h := _hours(t.created_at, t.first_response_at)) is not None]
    rated = [t.rating for t in tickets if t.rating]
    staff = list(db.scalars(select(User).where(User.role.in_(("admin", "tech_support", "trainer")),
                                               User.is_active.is_(True))))
    workload = []
    for u in staff:
        mine = [t for t in db.scalars(select(SupportTicket).where(SupportTicket.assignee_id == u.id))]
        if not mine and u.role == "trainer":
            continue
        workload.append({**_person(u), "open": sum(1 for t in mine if t.status in sv.OPEN_STATES),
                         "resolved": sum(1 for t in mine if t.status in ("resolved", "closed")),
                         "avg_rating": round(sum(r) / len(r), 2) if (r := [t.rating for t in mine if t.rating])
                         else None})
    rec = dict(db.execute(select(RecoveryEvent.outcome, func.count(RecoveryEvent.id))
                          .where(RecoveryEvent.at >= since).group_by(RecoveryEvent.outcome)).all())
    rec_kind = [{"kind": k, "outcome": o, "count": c} for k, o, c in db.execute(
        select(RecoveryEvent.kind, RecoveryEvent.outcome, func.count(RecoveryEvent.id))
        .where(RecoveryEvent.at >= since).group_by(RecoveryEvent.kind, RecoveryEvent.outcome))]
    frequent = [{"module": m, "module_label": help_kb.MODULE_LABELS.get(m, m), "category": c,
                 "category_label": help_kb.CATEGORIES.get(c, c), "count": n} for m, c, n in db.execute(
        select(SupportTicket.module, SupportTicket.category, func.count(SupportTicket.id))
        .where(SupportTicket.created_at >= since).group_by(SupportTicket.module, SupportTicket.category)
        .order_by(func.count(SupportTicket.id).desc()).limit(8))]
    incidents = list(db.scalars(select(Incident).where(Incident.last_seen >= since)))
    return {
        "days": days, "total": len(tickets),
        "open": sum(1 for t in tickets if t.status in ("open", "reopened")),
        "assigned": sum(1 for t in tickets if t.status == "assigned"),
        "in_progress": sum(1 for t in tickets if t.status == "in_progress"),
        "waiting_user": sum(1 for t in tickets if t.status == "waiting_user"),
        "resolved": sum(1 for t in tickets if t.status in ("resolved", "closed")),
        "escalated": sum(1 for t in tickets if t.escalated),
        "critical_incidents": sum(1 for i in incidents if i.severity == "critical" and i.status not in
                                  ("resolved", "closed")),
        "open_incidents": sum(1 for i in incidents if i.status not in ("resolved", "closed")),
        "avg_resolution_hours": round(sum(res_h) / len(res_h), 1) if res_h else None,
        "avg_first_response_hours": round(sum(first_h) / len(first_h), 1) if first_h else None,
        "by_status": by("status"), "by_category": by("category"), "by_role": by("requester_role"),
        "by_team": by("team"), "by_priority": by("priority"), "frequent": frequent, "workload": workload,
        "recovery": {"recovered": rec.get("recovered", 0), "failed": rec.get("failed", 0) + rec.get("gave_up", 0),
                     "by_kind": rec_kind},
        "satisfaction": {"rated": len(rated), "average": round(sum(rated) / len(rated), 2) if rated else None,
                         "distribution": {str(i): rated.count(i) for i in range(1, 6)},
                         "confirmed_resolved": sum(1 for t in tickets if t.resolution_confirmed),
                         "reopened": sum(1 for t in tickets if t.reopen_count)},
    }


EXPORT_COLS = ["Ticket", "Created (UTC)", "Status", "Priority", "Category", "Module", "Team", "Assignee",
               "Requester role", "Subject", "Resolved (UTC)", "Resolution hours", "Rating", "Reopened", "Incident"]


def _export_rows(db: Session, status: str | None) -> list[list]:
    stmt = select(SupportTicket).order_by(SupportTicket.id)
    if status:
        stmt = stmt.where(SupportTicket.status == status)
    rows = []
    for t in db.scalars(stmt):
        h = _hours(t.created_at, t.resolved_at)
        rows.append([t.number, iso_utc(t.created_at), sv.LABEL.get(t.status), t.priority,
                     help_kb.CATEGORIES.get(t.category, t.category), help_kb.MODULE_LABELS.get(t.module, t.module),
                     t.team, t.assignee.full_name if t.assignee else "", t.requester_role or "", t.subject,
                     iso_utc(t.resolved_at) or "", round(h, 1) if h is not None else "", t.rating or "",
                     t.reopen_count, t.incident.number if t.incident else ""])
    return rows


def _safe_cell(v):
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else v


@router.get("/export.csv", summary="Support report (CSV, no message contents)")
def export_csv(status: str | None = None, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_COLS)
    for r in _export_rows(db, status):
        w.writerow([_safe_cell(v) for v in r])
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="support-tickets.csv"'})


@router.get("/export.xlsx", summary="Support report (Excel, no message contents)")
def export_xlsx(status: str | None = None, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Tickets"
    ws.append(EXPORT_COLS)
    for r in _export_rows(db, status):
        ws.append([str(v) if isinstance(v, str) else v for v in r])
        for c in ws[ws.max_row]:
            if isinstance(c.value, str):
                c.data_type = "s"
    out = io.BytesIO()
    wb.save(out)
    return StreamingResponse(io.BytesIO(out.getvalue()), media_type=
                             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="support-tickets.xlsx"'})


# --------------------------------------------------------------------------- notifications
def _note_out(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
            "read": n.read_at is not None, "created_at": iso_utc(n.created_at)}


@router.get("/notifications", summary="My notifications (newest first)")
def notifications(unread: bool = False, limit: int = Query(50, le=200), user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    return [_note_out(n) for n in db.scalars(stmt.order_by(Notification.id.desc()).limit(limit))]


@router.get("/notifications/unread-count", summary="Unread notification count")
def unread_count(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"unread": db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                          Notification.read_at.is_(None))) or 0}


class ReadIn(BaseModel):
    ids: list[int] = []
    all: bool = False


@router.post("/notifications/read", summary="Mark notifications as read")
def mark_read(body: ReadIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if not body.all:
        stmt = stmt.where(Notification.id.in_(body.ids or [-1]))
    n = 0
    for row in db.scalars(stmt):
        row.read_at = utcnow()
        n += 1
    db.commit()
    return {"marked": n}


# --------------------------------------------------------------------------- feedback & feature requests
class FeedbackIn(BaseModel):
    kind: Literal["feedback", "feature"]
    message: str = Field(min_length=5, max_length=3000)
    module: str = Field("general", max_length=32)
    rating: int | None = Field(None, ge=1, le=5)


def _fb_out(f: Feedback, admin_view: bool) -> dict:
    return {"id": f.id, "kind": f.kind, "module": f.module, "module_label": help_kb.MODULE_LABELS.get(f.module,
            f.module), "rating": f.rating, "message": f.message, "status": f.status,
            "admin_note": f.admin_note, "created_at": iso_utc(f.created_at),
            "user": (_person(f.user) if admin_view else None), "user_role": f.user_role}


@router.post("/feedback", status_code=201, summary="Send feedback or a feature request")
def send_feedback(body: FeedbackIn, request: Request, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    ratelimit.feedback_limit.hit(f"user:{user.id}")
    if body.module not in help_kb.MODULE_LABELS:
        raise HTTPException(422, "Unknown module.")
    f = Feedback(user_id=user.id, user_role=user.role, kind=body.kind, module=body.module, rating=body.rating,
                 message=sanitize.credentials(body.message, 3000))
    db.add(f)
    db.flush()
    notify.send(db, notify.admins(db), f"feedback.{body.kind}", f"New {'feature request' if body.kind == 'feature' else 'feedback'}"
                f" ({help_kb.MODULE_LABELS[body.module]})", body.message[:200], "/support?tab=feedback",
                exclude=user.id)
    audit(db, user, f"feedback.{body.kind}", f"Sent {body.kind}", entity_type="feedback", entity_id=f.id,
          request=request)
    db.commit()
    return _fb_out(f, False)


@router.get("/feedback/mine", summary="Feedback I sent")
def my_feedback(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [_fb_out(f, False) for f in db.scalars(select(Feedback).where(Feedback.user_id == user.id)
                                                   .order_by(Feedback.id.desc()).limit(100))]


@router.get("/feedback", summary="All feedback and feature requests (administrators)")
def all_feedback(kind: str | None = None, status: str | None = None, _: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    stmt = select(Feedback).order_by(Feedback.id.desc()).limit(500)
    if kind:
        stmt = stmt.where(Feedback.kind == kind)
    if status:
        stmt = stmt.where(Feedback.status == status)
    rows = list(db.scalars(stmt))
    recurring = {}
    for f in rows:
        recurring[f.module] = recurring.get(f.module, 0) + 1
    return {"items": [_fb_out(f, True) for f in rows],
            "recurring": sorted(({"module": m, "module_label": help_kb.MODULE_LABELS.get(m, m), "count": c}
                                 for m, c in recurring.items()), key=lambda x: -x["count"])[:8],
            "avg_rating": round(sum(r) / len(r), 2) if (r := [f.rating for f in rows if f.rating]) else None}


class FeedbackUpdate(BaseModel):
    status: Literal["new", "reviewed", "planned", "done", "declined"]
    admin_note: str | None = Field(None, max_length=1000)


@router.patch("/feedback/{fid}", summary="Review feedback (administrators)")
def review_feedback(fid: int, body: FeedbackUpdate, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    f = db.get(Feedback, fid)
    if not f:
        raise HTTPException(404, "Feedback not found.")
    f.status, f.admin_note = body.status, body.admin_note
    if f.user_id and body.status in ("planned", "done", "declined"):
        notify.send(db, [f.user_id], "feedback.reviewed", f"Your {'feature request' if f.kind == 'feature' else 'feedback'}"
                    f" was marked {body.status}", body.admin_note, "/help?tab=feedback")
    audit(db, admin, "feedback.reviewed", f"Feedback {f.id} → {body.status}", entity_type="feedback",
          entity_id=f.id, request=request)
    db.commit()
    return _fb_out(f, True)


# --------------------------------------------------------------------------- browser error reports
class ClientErrorIn(BaseModel):
    kind: Literal["render", "script", "api", "network", "timeout", "recovery"]
    message: str = Field("", max_length=2000)
    stack: str | None = Field(None, max_length=8000)
    component_stack: str | None = Field(None, max_length=4000)
    page: str | None = Field(None, max_length=300)
    api_path: str | None = Field(None, max_length=300)
    method: str | None = Field(None, max_length=8)
    status: int | None = None
    request_id: str | None = Field(None, max_length=40)
    app_version: str | None = Field(None, max_length=32)
    attempts: int | None = Field(None, ge=1, le=10)
    outcome: Literal["recovered", "failed", "gave_up"] | None = None


def optional_user(request: Request, db: Session) -> User | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    try:
        payload = _decode(auth.split(" ", 1)[1])
        u = db.get(User, int(payload["sub"]))
        return u if u and u.is_active else None
    except Exception:
        return None


@router.post("/client-errors", status_code=202, summary="Browser error report (sanitized; no auth required)")
def client_error(body: ClientErrorIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    ratelimit.client_error_limit.hit(ip)
    user = optional_user(request, db)
    if body.kind == "recovery":
        monitoring.record_recovery("api_retry" if body.api_path else "frontend_recovery",
                                   monitoring.module_for_path(body.api_path) if body.api_path else "frontend",
                                   body.outcome or "recovered", attempts=body.attempts or 1,
                                   detail=f"{body.method or ''} {sanitize.route(body.api_path) or body.page or ''}: "
                                          f"{body.message}"[:400], db=db)
        db.commit()
        return {"recorded": "recovery"}
    if body.request_id and db.scalar(select(ErrorEvent.id).where(ErrorEvent.request_id == body.request_id,
                                                                 ErrorEvent.source == "backend")):
        return {"recorded": "duplicate", "note": "The server already recorded this error."}
    if body.kind == "render":
        category, module, sev, force = "frontend_render", "frontend", "medium", True
    elif body.kind == "script":
        category, module, sev, force = "frontend_error", "frontend", "low", False
    elif body.kind == "network":
        category, module, sev, force = "network", monitoring.module_for_path(body.api_path), "high", False
    elif body.kind == "timeout":
        category, module, sev, force = "timeout", monitoring.module_for_path(body.api_path), "high", False
    else:
        st = body.status or 0
        category = f"http_{st}" if st in (502, 503, 504) else "client_http_500" if st >= 500 else f"http_{st}"
        module, sev, force = monitoring.module_for_path(body.api_path), "high" if st >= 500 else "low", False
        if st < 500:
            return {"recorded": "ignored", "note": "Client errors (4xx) are expected answers, not incidents."}
    stack = "\n".join(x for x in (body.stack, body.component_stack) if x)
    r = monitoring.record_error(source="frontend", category=category, module=module, severity=sev,
                                message=body.message or category, stack=stack or None, status_code=body.status,
                                method=body.method, path=body.api_path or body.page, request_id=body.request_id,
                                user=user, user_role=user.role if user else "anonymous",
                                app_version=body.app_version, force_incident=force, db=db)
    db.commit()
    return {"recorded": "error", "incident": r.get("incident")}
