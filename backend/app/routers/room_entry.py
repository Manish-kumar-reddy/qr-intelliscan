"""Cinema-style meeting-room entry: booking tickets, door verification, recorded exits and the entry log.

Digital authorisation only. Nothing here unlocks a door, and nothing here may ever be required to *leave* a room:
exits are recorded on request and are never refused. Hardware (ESP32 / Raspberry Pi readers, smart locks) can be added
later by calling POST /api/room-entry/verify from a signed-in operator device; no hardware is simulated.
"""
from __future__ import annotations

import base64
import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..database import get_db
from ..models import MeetingRoom, RoomBooking, RoomEntryEvent, User
from ..security import get_current_user, require_admin
from ..services import room_tickets as rt
from ..services.company import get_company
from ..services.id_cards import qr_png
from ..services.rooms import booking_out
from ..utils import audit, get_setting, iso_utc, now_utc, qr_url, set_setting, to_local

router = APIRouter(prefix="/api/room-entry", tags=["Meeting room entry"])


def require_operator(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    if not rt.is_operator(db, user):
        raise HTTPException(403, {"reason": "not_operator", "message":
                                  "Only administrators, trainers and assigned room operators can verify room tickets."})
    return user


def _room(db: Session, rid: int) -> MeetingRoom:
    r = db.get(MeetingRoom, rid)
    if not r:
        raise HTTPException(404, "Meeting room not found.")
    return r


def _own_booking(db: Session, bid: int, user: User) -> RoomBooking:
    """The ticket belongs to the booking owner; administrators can open any ticket."""
    b = db.get(RoomBooking, bid)
    if not b:
        raise HTTPException(404, "Booking not found.")
    if b.created_by != user.id and user.role != "admin":
        raise HTTPException(403, {"reason": "not_owner", "message": "Only the booking owner can open this ticket."})
    return b


# --------------------------------------------------------------------------- tickets (owner)
@router.get("/bookings/{bid}/ticket", summary="Booking ticket: QR, validity, entry and exit history (owner / admin)")
def get_ticket(bid: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = _own_booking(db, bid, user)
    st = rt.state(b)
    out = {"booking": booking_out(b, user), "state": st, "server_now": iso_utc(now_utc()),
           "ended_early_at": iso_utc(b.ended_early_at), "history": rt.booking_history(db, b),
           "ticket_url": None, "qr": None}
    if st in ("not_started", "active"):
        token = rt.ensure_token(db, b)
        db.commit()
        url = qr_url("t", token, request)
        out["ticket_url"] = url
        out["qr"] = "data:image/png;base64," + base64.b64encode(qr_png(url)).decode()
    return out


def _ticket_file(db: Session, b: RoomBooking, request: Request, fmt: str) -> Response:
    if not rt.usable(b):
        raise HTTPException(409, {"reason": rt.state(b), "message": "This booking has no valid ticket any more."})
    token = rt.ensure_token(db, b)
    db.commit()
    img = rt.ticket_image(b, get_company(db), qr_url("t", token, request))
    name = f"room-ticket-{b.id}.{fmt}"
    data, media = (rt.ticket_png(img), "image/png") if fmt == "png" else (rt.ticket_pdf(img), "application/pdf")
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                     "Cache-Control": "no-store"})


@router.get("/bookings/{bid}/ticket.png", summary="Ticket as PNG (owner / admin)")
def ticket_png(bid: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _ticket_file(db, _own_booking(db, bid, user), request, "png")


@router.get("/bookings/{bid}/ticket.pdf", summary="Printable ticket PDF (owner / admin)")
def ticket_pdf(bid: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _ticket_file(db, _own_booking(db, bid, user), request, "pdf")


@router.post("/bookings/{bid}/ticket/reissue", summary="Replace the ticket QR; earlier copies stop working")
def reissue_ticket(bid: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = _own_booking(db, bid, user)
    if not rt.usable(b):
        raise HTTPException(409, {"reason": rt.state(b), "message": "This booking has no valid ticket any more."})
    rt.reissue(db, b, user)
    audit(db, user, "booking.ticket_reissued", f"{user.full_name} reissued the room ticket for booking #{b.id}",
          entity_type="booking", entity_id=b.id, request=request)
    db.commit()
    return get_ticket(bid, request, user, db)


@router.get("/tickets/{token}", summary="What a scanned ticket refers to (no entry is granted here)")
def ticket_info(token: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The general scanner shows this. Booking owner, admins and operators see the purpose and owner; everyone
    else only the room, time and validity. Nothing is logged as an entry."""
    tok = rt.ticket_token_from(token)
    b = db.scalar(select(RoomBooking).where(RoomBooking.ticket_token == tok)) if tok else None
    if b is None:
        revoked = bool(tok) and db.scalar(select(RoomEntryEvent.id).where(
            RoomEntryEvent.kind == "reissue", RoomEntryEvent.token_hash == rt.token_hash(tok)).limit(1))
        raise HTTPException(404, {"reason": "revoked" if revoked else "invalid", "message":
                                  "This ticket was replaced by a newer one." if revoked else
                                  "No booking matches this ticket."})
    st = rt.state(b)
    full = b.created_by == user.id or rt.is_operator(db, user)
    return {"state": st, "server_now": iso_utc(now_utc()), "is_mine": b.created_by == user.id,
            "can_operate": rt.is_operator(db, user),
            "room": {"id": b.room.id, "name": b.room.name, "room_number": b.room.room_number, "floor": b.room.floor},
            "start_at": iso_utc(b.start_at), "end_at": iso_utc(b.end_at), "booking_id": b.id if full else None,
            "purpose": b.purpose if full else None, "owner": rt.owner_out(b.creator, b) if full else None}


# --------------------------------------------------------------------------- door (operators)
@router.get("/access", summary="Can the signed-in user operate the room-entry scanner? Rooms to choose from")
def access(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ok = rt.is_operator(db, user)
    rooms = db.scalars(select(MeetingRoom).order_by(MeetingRoom.floor, MeetingRoom.room_number)).all() if ok else []
    return {"can_operate": ok, "can_manage": user.role == "admin", "server_now": iso_utc(now_utc()),
            "rooms": [{"id": r.id, "name": r.name, "room_number": r.room_number, "floor": r.floor,
                       "is_active": r.is_active} for r in rooms]}


class VerifyIn(BaseModel):
    room_id: int
    payload: str = Field(..., min_length=1, max_length=2000)
    source: Literal["camera", "scanner", "manual"] = "camera"


@router.post("/verify", summary="Verify a ticket at a room door (operators). Every attempt is logged.")
def verify(body: VerifyIn, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    room = _room(db, body.room_id)
    out = rt.verify(db, room, body.payload, user, body.source)
    db.commit()
    return out


class ExitIn(BaseModel):
    room_id: int
    booking_id: int | None = None
    payload: str | None = Field(None, max_length=2000)
    source: Literal["camera", "scanner", "manual"] = "manual"


@router.post("/exit", summary="Record an exit (operators). Never refused; no ticket needed.")
def record_exit(body: ExitIn, user: User = Depends(require_operator), db: Session = Depends(get_db)):
    room = _room(db, body.room_id)
    b = db.get(RoomBooking, body.booking_id) if body.booking_id else None
    if b is None and body.payload:
        tok = rt.ticket_token_from(body.payload)
        b = db.scalar(select(RoomBooking).where(RoomBooking.ticket_token == tok)) if tok else None
    out = rt.record_exit(db, room, user, b, body.source)
    db.commit()
    return out


# --------------------------------------------------------------------------- log
def _log_query(db: Session, user: User, date_from: str | None, date_to: str | None, room_id: int | None,
               result: str | None, kind: str | None):
    stmt = select(RoomEntryEvent).options(
        selectinload(RoomEntryEvent.room), selectinload(RoomEntryEvent.booking),
        selectinload(RoomEntryEvent.owner), selectinload(RoomEntryEvent.operator))
    if user.role != "admin":
        stmt = stmt.where(RoomEntryEvent.operator_id == user.id)       # operators see their own scans
    tz = get_settings().tz

    def utc(day: str, end: bool) -> datetime:
        try:
            d = datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(422, "Dates must be YYYY-MM-DD.")
        if end:
            d += timedelta(days=1)
        return d.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)

    if date_from:
        stmt = stmt.where(RoomEntryEvent.created_at >= utc(date_from, False))
    if date_to:
        stmt = stmt.where(RoomEntryEvent.created_at < utc(date_to, True))
    if room_id:
        stmt = stmt.where(RoomEntryEvent.room_id == room_id)
    if result:
        stmt = stmt.where(RoomEntryEvent.result == result)
    if kind:
        stmt = stmt.where(RoomEntryEvent.kind == kind)
    return stmt.order_by(RoomEntryEvent.created_at.desc(), RoomEntryEvent.id.desc())


Result = Literal["granted", "denied", "recorded"]
Kind = Literal["entry", "exit", "reissue"]


@router.get("/logs", summary="Entry / exit log with filters (admin: all; operators: their own scans)")
def logs(date_from: str | None = None, date_to: str | None = None, room_id: int | None = None,
         result: Result | None = None, kind: Kind | None = None, limit: int = Query(200, ge=1, le=2000),
         user: User = Depends(require_operator), db: Session = Depends(get_db)):
    rows = db.scalars(_log_query(db, user, date_from, date_to, room_id, result, kind).limit(limit)).all()
    items = [rt.event_row(ev) for ev in rows]
    return {"items": items, "counts": {k: sum(1 for i in items if i["result"] == k)
                                       for k in ("granted", "denied", "recorded")},
            "note": "A granted scan means the ticket was valid at that moment. It is not proof that anyone "
                    "physically entered or is inside the room."}


@router.get("/logs.csv", summary="Entry / exit log as CSV")
def logs_csv(date_from: str | None = None, date_to: str | None = None, room_id: int | None = None,
             result: Result | None = None, kind: Kind | None = None, user: User = Depends(require_operator),
             db: Session = Depends(get_db)):
    rows = db.scalars(_log_query(db, user, date_from, date_to, room_id, result, kind).limit(20000)).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Time (IST)", "Event", "Result", "Reason", "Room", "Booking ID", "Purpose", "Booking owner",
                "Operator", "Source", "Details"])
    for ev in rows:
        r = rt.event_row(ev)
        w.writerow([to_local(ev.created_at).strftime("%Y-%m-%d %H:%M:%S"), r["kind"], r["result"],
                    r["reason_label"], r["room"] or "", r["booking_id"] or "", _csv_safe(r["purpose"]),
                    _csv_safe(r["owner"]), _csv_safe(r["operator"]), r["source"] or "", _csv_safe(r["message"])])
    w.writerow([])
    w.writerow(["Note: a granted scan means the ticket was valid at that moment; it is not proof of physical "
                "occupancy."])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="room-entry-log.csv"',
                             "Cache-Control": "no-store"})


def _csv_safe(v) -> str:
    """Neutralise spreadsheet formulas in user-provided text (CSV injection)."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# --------------------------------------------------------------------------- operators (admin)
class OperatorsIn(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=500)


def _operators_out(db: Session) -> dict:
    ids = set(get_setting(db, "room_operators") or [])
    people = db.scalars(select(User).where(User.is_active.is_(True), User.role.in_(("employee", "tech_support")))
                        .order_by(User.full_name)).all()
    return {"assigned": sorted(ids),
            "always": "Administrators and trainers can always verify room tickets.",
            "candidates": [{"id": u.id, "name": u.full_name, "username": u.username, "role": u.role,
                            "assigned": u.id in ids} for u in people]}


@router.get("/operators", summary="Assigned room operators (admin)")
def get_operators(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _operators_out(db)


@router.put("/operators", summary="Assign room operators (admin)")
def put_operators(body: OperatorsIn, request: Request, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    valid = set(db.scalars(select(User.id).where(User.id.in_(body.user_ids or [0]),
                                                 User.role.in_(("employee", "tech_support")))))
    unknown = sorted(set(body.user_ids) - valid)
    if unknown:
        raise HTTPException(422, {"reason": "invalid_users", "message":
                                  "Only employee and tech-support accounts can be assigned as room operators."})
    set_setting(db, "room_operators", sorted(valid))
    audit(db, admin, "room_entry.operators", f"{admin.full_name} set {len(valid)} room operator(s)",
          entity_type="setting", details={"user_ids": sorted(valid)}, request=request)
    db.commit()
    return _operators_out(db)
