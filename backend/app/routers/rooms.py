from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import MeetingRoom, RoomBooking, User, new_token
from ..security import get_current_user, require_admin, require_roles
from ..services.ai import generate_structured
from ..services.rooms import booking_out, can_manage_booking, find_free_rooms, next_free_slot, room_status
from ..services.uploads import delete_upload, save_image, upload_url
from ..utils import audit, iso_utc, local_now, now_utc, parse_to_utc, qr_url, to_local

# Who may reserve rooms. Employees and interns can only view availability.
require_booker = require_roles("admin", "trainer")

router = APIRouter(prefix="/api/rooms", tags=["Meeting rooms"])


class RoomIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    room_number: str = Field(..., min_length=1, max_length=32)
    floor: str | None = Field(None, max_length=32)
    capacity: int = Field(..., ge=1, le=1000)
    facilities: list[str] = Field(default_factory=list, max_length=30)
    is_active: bool = True


class BookingIn(BaseModel):
    room_id: int
    purpose: str = Field(..., min_length=2, max_length=200)
    organizer: str | None = Field(None, max_length=120)
    attendees: int | None = Field(None, ge=1, le=1000)
    start_at: str
    end_at: str


class FindIn(BaseModel):
    query: str = Field(..., min_length=5, max_length=500)


class AIRoomQuery(BaseModel):
    date: str = Field(..., description="YYYY-MM-DD in office local time")
    start_time: str = Field(..., description="HH:MM 24-hour")
    end_time: str = Field(..., description="HH:MM 24-hour")
    attendees: int = Field(1, ge=1, le=1000)
    facilities: list[str] = Field(default_factory=list)
    purpose: str | None = None


def room_out(db: Session, r: MeetingRoom, request: Request | None, with_status: bool = True) -> dict:
    out = {"id": r.id, "name": r.name, "room_number": r.room_number, "floor": r.floor, "capacity": r.capacity,
           "facilities": r.facilities or [], "image_url": upload_url(r.image_path), "is_active": r.is_active,
           "qr_token": r.qr_token, "qr_url": qr_url("r", r.qr_token, request),
           "qr_image": f"/api/public/qr/r/{r.qr_token}.png"}
    if with_status:
        out["status"] = room_status(db, r)
    return out


def _room(db: Session, rid: int) -> MeetingRoom:
    r = db.get(MeetingRoom, rid)
    if not r:
        raise HTTPException(404, "Meeting room not found.")
    return r


# --------------------------------------------------------------------------- rooms
@router.get("", summary="Rooms with live availability")
def list_rooms(request: Request, include_inactive: bool = False, _: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    stmt = select(MeetingRoom).order_by(MeetingRoom.floor, MeetingRoom.room_number)
    if not include_inactive:
        stmt = stmt.where(MeetingRoom.is_active.is_(True))
    return [room_out(db, r, request) for r in db.scalars(stmt)]


@router.get("/by-token/{token}", summary="Room opened by scanning its door QR")
def by_token(token: str, request: Request, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(MeetingRoom).where(MeetingRoom.qr_token == token))
    if not r:
        raise HTTPException(404, "This QR code is not linked to a meeting room.")
    return room_out(db, r, request)


@router.get("/utilization", summary="Booked hours per room over the last N days")
def utilization(days: int = 7, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    days = max(1, min(days, 90))
    end = now_utc()
    start = end - timedelta(days=days)
    available_hours = days * 8 * 5 / 7  # 8 working hours, 5 working days a week
    rooms = list(db.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True)).order_by(MeetingRoom.name)))
    booked: dict[int, float] = defaultdict(float)
    for room_id, b_start, b_end in db.execute(
            select(RoomBooking.room_id, RoomBooking.start_at, RoomBooking.end_at)
            .where(RoomBooking.room_id.in_([r.id for r in rooms] or [-1]), RoomBooking.status == "confirmed",
                   RoomBooking.start_at < end, RoomBooking.end_at > start)):
        booked[room_id] += (min(b_end, end) - max(b_start, start)).total_seconds() / 3600
    out = []
    for r in rooms:
        hours = booked[r.id]
        out.append({"room_id": r.id, "name": r.name, "booked_hours": round(hours, 1),
                    "utilization_pct": round(min(100, 100 * hours / available_hours), 1)})
    return out


@router.get("/bookings", summary="Bookings in a time range (calendar / timeline)")
def bookings(start: str | None = None, end: str | None = None, room_id: int | None = None,
             include_cancelled: bool = False, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = parse_to_utc(start) if start else now_utc() - timedelta(days=1)
    e = parse_to_utc(end) if end else s + timedelta(days=14)
    stmt = select(RoomBooking).where(RoomBooking.start_at < e, RoomBooking.end_at > s).order_by(RoomBooking.start_at)
    if not include_cancelled:
        stmt = stmt.where(RoomBooking.status == "confirmed")
    if room_id:
        stmt = stmt.where(RoomBooking.room_id == room_id)
    return [booking_out(b, user) for b in db.scalars(stmt)]


@router.get("/bookings/mine", summary="Bookings created by the current user (admin / trainer)")
def my_bookings(scope: Literal["upcoming", "past", "cancelled", "all"] = "upcoming",
                user: User = Depends(require_booker), db: Session = Depends(get_db)):
    now = now_utc()
    stmt = select(RoomBooking).where(RoomBooking.created_by == user.id)
    if scope == "upcoming":
        stmt = stmt.where(RoomBooking.status == "confirmed", RoomBooking.end_at > now).order_by(RoomBooking.start_at)
    elif scope == "past":
        stmt = stmt.where(RoomBooking.status == "confirmed", RoomBooking.end_at <= now) \
            .order_by(RoomBooking.start_at.desc())
    elif scope == "cancelled":
        stmt = stmt.where(RoomBooking.status == "cancelled").order_by(RoomBooking.start_at.desc())
    else:
        stmt = stmt.order_by(RoomBooking.start_at.desc())
    items = [booking_out(b, user) for b in db.scalars(stmt.limit(500))]
    counts = {
        "upcoming": db.scalar(select(func.count(RoomBooking.id)).where(
            RoomBooking.created_by == user.id, RoomBooking.status == "confirmed", RoomBooking.end_at > now)),
        "past": db.scalar(select(func.count(RoomBooking.id)).where(
            RoomBooking.created_by == user.id, RoomBooking.status == "confirmed", RoomBooking.end_at <= now)),
        "cancelled": db.scalar(select(func.count(RoomBooking.id)).where(
            RoomBooking.created_by == user.id, RoomBooking.status == "cancelled")),
    }
    return {"items": items, "counts": counts}


@router.get("/availability", summary="Rooms free for an interval")
def availability(start: str, end: str, capacity: int = 1, request: Request = None,
                 _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s, e = parse_to_utc(start), parse_to_utc(end)
    if e <= s:
        raise HTTPException(422, "End must be after start.")
    return [room_out(db, r, request, with_status=False) for r in find_free_rooms(db, s, e, capacity)]


@router.get("/{rid}", summary="Room details")
def get_room(rid: int, request: Request, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return room_out(db, _room(db, rid), request)


@router.post("", status_code=201, summary="Create meeting room (admin)")
def create_room(body: RoomIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.scalar(select(MeetingRoom).where(MeetingRoom.room_number == body.room_number)):
        raise HTTPException(409, f"Room number {body.room_number} already exists.")
    r = MeetingRoom(**{**body.model_dump(), "facilities": [f.strip() for f in body.facilities if f.strip()]})
    db.add(r)
    db.flush()
    audit(db, admin, "room.created", f"Created room {r.name} ({r.room_number})", entity_type="room", entity_id=r.id,
          request=request)
    db.commit()
    return room_out(db, r, request)


@router.put("/{rid}", summary="Update meeting room (admin)")
def update_room(rid: int, body: RoomIn, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    r = _room(db, rid)
    clash = db.scalar(select(MeetingRoom).where(MeetingRoom.room_number == body.room_number, MeetingRoom.id != rid))
    if clash:
        raise HTTPException(409, f"Room number {body.room_number} already exists.")
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    audit(db, admin, "room.updated", f"Updated room {r.name}", entity_type="room", entity_id=r.id, request=request)
    db.commit()
    return room_out(db, r, request)


@router.post("/{rid}/image", summary="Upload room image (admin)")
async def room_image(rid: int, request: Request, file: UploadFile = File(...), admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)):
    r = _room(db, rid)
    path = await save_image(file, "rooms", max_size=1200)
    delete_upload(r.image_path)
    r.image_path = path
    audit(db, admin, "room.image", f"Updated image for {r.name}", entity_type="room", entity_id=r.id, request=request)
    db.commit()
    return room_out(db, r, request)


@router.post("/{rid}/regenerate-qr", summary="Issue a new door QR (admin)")
def room_regen(rid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    r = _room(db, rid)
    r.qr_token = new_token()
    audit(db, admin, "room.qr_regenerated", f"Re-issued QR for {r.name}", entity_type="room", entity_id=r.id,
          request=request)
    db.commit()
    return room_out(db, r, request)


# --------------------------------------------------------------------------- bookings
def _validate_interval(s: datetime, e: datetime, *, allow_past_start: bool = False) -> None:
    if e <= s:
        raise HTTPException(422, "End time must be after start time.")
    if not allow_past_start and s < now_utc() - timedelta(minutes=5):
        raise HTTPException(422, "Bookings must start in the future.")
    if e - s > timedelta(hours=12):
        raise HTTPException(422, "A single booking cannot exceed 12 hours.")
    if e - s < timedelta(minutes=10):
        raise HTTPException(422, "Bookings must be at least 10 minutes long.")


def _conflict(db: Session, room_id: int, s: datetime, e: datetime, exclude: int | None = None) -> RoomBooking | None:
    stmt = select(RoomBooking).where(RoomBooking.room_id == room_id, RoomBooking.status == "confirmed",
                                     RoomBooking.start_at < e, RoomBooking.end_at > s)
    if exclude:
        stmt = stmt.where(RoomBooking.id != exclude)
    return db.scalar(stmt)


def _conflict_error(db: Session, c: RoomBooking, s: datetime, e: datetime, attendees: int | None = None,
                    exclude: int | None = None, viewer: User | None = None) -> HTTPException:
    """409 that names the clashing reservation and suggests the next free slot and other free rooms."""
    a, z = to_local(c.start_at), to_local(c.end_at)
    nxt = next_free_slot(db, c.room_id, s, e - s, exclude=exclude)
    others = [r for r in find_free_rooms(db, s, e, attendees or 1) if r.id != c.room_id][:4]
    by = c.booked_by_name or (c.creator.full_name if c.creator else "another user")
    message = (f"{c.room.name} is already booked {a:%d %b %Y, %I:%M %p} – {z:%I:%M %p} IST "
               f"for “{c.purpose}” (booked by {by}).")
    if nxt:
        n1, n2 = to_local(nxt), to_local(nxt + (e - s))
        message += f" Next free {int((e - s).total_seconds() // 60)}-minute slot: {n1:%d %b, %I:%M %p} – {n2:%I:%M %p}."
    return HTTPException(409, {
        "reason": "overlap", "message": message,
        "conflict": booking_out(c, viewer),
        "requested": {"room_id": c.room_id, "start_at": iso_utc(s), "end_at": iso_utc(e)},
        "next_available": {"room_id": c.room_id, "start_at": iso_utc(nxt), "end_at": iso_utc(nxt + (e - s))}
        if nxt else None,
        "alternative_rooms": [{"id": r.id, "name": r.name, "room_number": r.room_number, "capacity": r.capacity}
                              for r in others],
    })


def _parse_interval(body: BookingIn) -> tuple[datetime, datetime]:
    try:
        return parse_to_utc(body.start_at), parse_to_utc(body.end_at)
    except ValueError:
        raise HTTPException(422, "Invalid start or end time.")


def _bookable_room(db: Session, body: BookingIn) -> MeetingRoom:
    room = _room(db, body.room_id)
    if not room.is_active:
        raise HTTPException(409, "This room is not currently available for booking.")
    if body.attendees and body.attendees > room.capacity:
        raise HTTPException(422, f"{room.name} seats {room.capacity}; {body.attendees} attendees requested.")
    return room


def _managed_booking(db: Session, bid: int, user: User) -> RoomBooking:
    """Load an active booking the user is allowed to change (admins: any; trainers: their own)."""
    b = db.get(RoomBooking, bid)
    if not b or b.status != "confirmed":
        raise HTTPException(404, "Active booking not found.")
    if not can_manage_booking(user, b):
        raise HTTPException(403, {"reason": "not_owner", "message":
                                  "You can only modify or cancel bookings you created."})
    if b.end_at <= now_utc() or b.ended_early_at is not None:
        raise HTTPException(409, {"reason": "ended", "message": "This booking has already ended."})
    return b


def _flush_or_conflict(db: Session, room_id: int, s: datetime, e: datetime, exclude: int | None = None,
                       viewer: User | None = None) -> None:
    try:
        db.flush()  # the SQLite trigger rejects overlaps that slip through concurrently
    except IntegrityError as exc:
        db.rollback()
        if "BOOKING_OVERLAP" in str(exc):
            c = _conflict(db, room_id, s, e, exclude)
            raise (_conflict_error(db, c, s, e, exclude=exclude, viewer=viewer) if c else
                   HTTPException(409, {"reason": "overlap", "message": "This time slot was just booked by someone "
                                                                        "else. Refresh and try another time."}))
        raise


def _when(b: RoomBooking) -> str:
    a, z = to_local(b.start_at), to_local(b.end_at)
    return f"{a:%d %b %Y, %I:%M %p} – {z:%I:%M %p}"


@router.post("/bookings", status_code=201, summary="Create booking (admin / trainer)")
def create_booking(body: BookingIn, request: Request, user: User = Depends(require_booker),
                   db: Session = Depends(get_db)):
    room = _bookable_room(db, body)
    s, e = _parse_interval(body)
    _validate_interval(s, e)
    c = _conflict(db, room.id, s, e)
    if c:
        raise _conflict_error(db, c, s, e, body.attendees, viewer=user)
    b = RoomBooking(room_id=room.id, purpose=body.purpose.strip(), organizer=(body.organizer or "").strip() or None,
                    attendees=body.attendees, start_at=s, end_at=e, created_by=user.id,
                    booked_by_name=user.full_name, booked_by_role=user.role)
    db.add(b)
    _flush_or_conflict(db, room.id, s, e, viewer=user)
    audit(db, user, "booking.created", f"{user.full_name} ({user.role}) booked {room.name} for “{b.purpose}”, "
          f"{_when(b)}", entity_type="booking", entity_id=b.id,
          details={"room": room.name, "start_at": iso_utc(s), "end_at": iso_utc(e)}, request=request)
    db.commit()
    return booking_out(b, user)


@router.put("/bookings/{bid}", summary="Modify booking (admin: any; trainer: own)")
def update_booking(bid: int, body: BookingIn, request: Request, user: User = Depends(require_booker),
                   db: Session = Depends(get_db)):
    b = _managed_booking(db, bid, user)
    room = _bookable_room(db, body)
    s, e = _parse_interval(body)
    _validate_interval(s, e, allow_past_start=s == b.start_at)
    c = _conflict(db, room.id, s, e, exclude=b.id)
    if c:
        raise _conflict_error(db, c, s, e, body.attendees, exclude=b.id, viewer=user)
    before = {"room": b.room.name, "purpose": b.purpose, "start_at": iso_utc(b.start_at), "end_at": iso_utc(b.end_at)}
    b.room_id, b.purpose, b.organizer, b.attendees, b.start_at, b.end_at = (
        room.id, body.purpose.strip(), (body.organizer or "").strip() or None, body.attendees, s, e)
    b.updated_at = now_utc()
    _flush_or_conflict(db, room.id, s, e, exclude=b.id, viewer=user)
    db.refresh(b)
    audit(db, user, "booking.updated", f"{user.full_name} ({user.role}) modified “{b.purpose}” in {room.name}, "
          f"now {_when(b)}", entity_type="booking", entity_id=b.id,
          details={"before": before, "after": {"room": room.name, "purpose": b.purpose,
                                               "start_at": iso_utc(s), "end_at": iso_utc(e)}}, request=request)
    db.commit()
    return booking_out(b, user)


@router.post("/bookings/{bid}/cancel", summary="Cancel booking (admin: any; trainer: own)")
def cancel_booking(bid: int, request: Request, user: User = Depends(require_booker), db: Session = Depends(get_db)):
    b = _managed_booking(db, bid, user)
    b.status, b.cancelled_at, b.cancelled_by = "cancelled", now_utc(), user.id
    owner = "" if b.created_by == user.id else f" (booked by {b.booked_by_name or 'another user'})"
    audit(db, user, "booking.cancelled", f"{user.full_name} ({user.role}) cancelled “{b.purpose}” in "
          f"{b.room.name}{owner}", entity_type="booking", entity_id=b.id, request=request)
    db.commit()
    db.refresh(b)
    return booking_out(b, user)


@router.post("/bookings/{bid}/end", summary="End a meeting early: releases the room now and invalidates the ticket")
def end_booking_early(bid: int, request: Request, user: User = Depends(require_booker),
                      db: Session = Depends(get_db)):
    b = _managed_booking(db, bid, user)
    now = now_utc()
    if b.start_at > now:
        raise HTTPException(409, {"reason": "not_started", "message":
                                  "This meeting has not started yet. Cancel the booking instead."})
    b.ended_early_at = now
    b.end_at = max(now, b.start_at + timedelta(seconds=1))   # keeps end_at > start_at; the slot is free from now
    b.updated_at = now
    db.flush()
    audit(db, user, "booking.ended_early", f"{user.full_name} ({user.role}) ended “{b.purpose}” in {b.room.name} "
          f"early", entity_type="booking", entity_id=b.id, request=request)
    db.commit()
    db.refresh(b)
    return booking_out(b, user)


# --------------------------------------------------------------------------- AI assistant
def ai_find_rooms(db: Session, query: str, request: Request | None) -> dict:
    now = local_now()
    prompt = (f"Current office date/time: {now:%A %Y-%m-%d %H:%M} ({now.tzname()}).\n"
              "Extract a meeting-room search from the request. Resolve relative dates like 'tomorrow' or "
              "'next Monday' against the current date. Leave facilities as an empty list unless the request names equipment. Use 24-hour HH:MM times. If no end time is given assume "
              "one hour. If no attendee count is given use 1. facilities: only equipment explicitly requested "
              "(e.g. 'projector', 'video conferencing', 'whiteboard').\n"
              f"Request: <<<{query}>>>")

    def check(q: AIRoomQuery):
        datetime.strptime(q.date, "%Y-%m-%d")
        if datetime.strptime(q.end_time, "%H:%M") <= datetime.strptime(q.start_time, "%H:%M"):
            raise ValueError("end_time must be after start_time")

    result = generate_structured(prompt, AIRoomQuery, temperature=0.0, validator=check)
    q: AIRoomQuery = result.data
    # Guard against hallucinated requirements: keep only facilities actually mentioned in the request.
    lowered = query.lower()
    q.facilities = [f for f in q.facilities if f and any(w in lowered for w in f.lower().split() if len(w) > 3)]
    s = parse_to_utc(f"{q.date}T{q.start_time}")
    e = parse_to_utc(f"{q.date}T{q.end_time}")
    free = find_free_rooms(db, s, e, q.attendees, q.facilities)
    relaxed = [] if free or not q.facilities else find_free_rooms(db, s, e, q.attendees)
    return {
        "interpretation": {**q.model_dump(), "start_at": iso_utc(s), "end_at": iso_utc(e)},
        "in_past": s < now_utc(),
        "suggestions": [room_out(db, r, request, with_status=False) for r in free],
        "without_facilities": [room_out(db, r, request, with_status=False) for r in relaxed],
        "provider": result.provider, "model": result.model, "latency_ms": result.latency_ms,
    }


@router.post("/ai/find", summary="AI: natural-language room search against real availability (admin / trainer)")
def ai_find(body: FindIn, request: Request, user: User = Depends(require_booker), db: Session = Depends(get_db)):
    out = ai_find_rooms(db, body.query, request)
    audit(db, user, "ai.room_search", f"AI room search: {body.query[:120]}", entity_type="room", request=request)
    db.commit()
    return out
