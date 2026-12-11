"""Room availability derived from server time and the booking schedule."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MeetingRoom, RoomBooking
from ..utils import iso_utc, now_utc


def can_manage_booking(user, b: RoomBooking) -> bool:
    """Admins manage every booking; trainers only the bookings they created."""
    if user is None:
        return False
    return user.role == "admin" or (user.role == "trainer" and b.created_by == user.id)


def booking_out(b: RoomBooking, viewer=None) -> dict:
    name = b.booked_by_name or (b.creator.full_name if b.creator else None)
    role = b.booked_by_role or (b.creator.role if b.creator else None)
    out = {
        "id": b.id, "room_id": b.room_id, "room_name": b.room.name if b.room else None,
        "room_number": b.room.room_number if b.room else None,
        "purpose": b.purpose, "organizer": b.organizer or name,
        "booked_by": name, "booked_by_role": role, "booked_by_id": b.created_by,
        "attendees": b.attendees, "start_at": iso_utc(b.start_at), "end_at": iso_utc(b.end_at),
        "status": b.status, "created_at": iso_utc(b.created_at), "updated_at": iso_utc(b.updated_at),
        "cancelled_at": iso_utc(b.cancelled_at),
        "cancelled_by": b.canceller.full_name if b.cancelled_by and b.canceller else None,
    }
    out["ended_early_at"] = iso_utc(b.ended_early_at)
    if viewer is not None:
        now = now_utc()
        live = b.status == "confirmed" and b.end_at > now and b.ended_early_at is None
        out["is_mine"] = b.created_by == viewer.id
        out["can_manage"] = can_manage_booking(viewer, b) and live
        # Ticket: the booking owner (and administrators) while the booking has not ended.
        out["has_ticket"] = live and (b.created_by == viewer.id or viewer.role == "admin")
        out["can_end_early"] = out["can_manage"] and b.start_at <= now
    return out


def room_states(db: Session, rooms: list[MeetingRoom], at: datetime | None = None) -> dict[int, str]:
    """{room id: available | reserved | occupied} for many rooms in one query - the same rule as room_status():
    occupied while a booking is running, reserved when one starts within 30 minutes."""
    at = at or now_utc()
    states = {r.id: "available" for r in rooms}
    if not rooms:
        return states
    for room_id, start, end in db.execute(
            select(RoomBooking.room_id, RoomBooking.start_at, RoomBooking.end_at)
            .where(RoomBooking.room_id.in_(list(states)), RoomBooking.status == "confirmed",
                   RoomBooking.end_at > at, RoomBooking.start_at <= at + timedelta(minutes=30))):
        if start <= at < end:
            states[room_id] = "occupied"
        elif states[room_id] == "available":
            states[room_id] = "reserved"
    return states


def room_status(db: Session, room: MeetingRoom, at: datetime | None = None) -> dict:
    at = at or now_utc()
    upcoming = list(db.scalars(
        select(RoomBooking)
        .where(RoomBooking.room_id == room.id, RoomBooking.status == "confirmed", RoomBooking.end_at > at)
        .order_by(RoomBooking.start_at)
        .limit(25)
    ))
    current = next((b for b in upcoming if b.start_at <= at < b.end_at), None)
    soon = next((b for b in upcoming if b.start_at > at), None)

    if current:
        # Walk forward through back-to-back bookings to find the next free moment.
        free_at = current.end_at
        for b in upcoming:
            if b.start_at <= free_at < b.end_at or (b.start_at == free_at):
                free_at = max(free_at, b.end_at)
        state, next_free = "occupied", free_at
    elif soon and soon.start_at - at <= timedelta(minutes=30):
        state, next_free = "reserved", at
    else:
        state, next_free = "available", at
    return {
        "state": state,  # available | reserved (starts within 30 min) | occupied
        "current_booking": booking_out(current) if current else None,
        "next_booking": booking_out(soon) if soon else None,
        "next_available_at": iso_utc(next_free),
        "upcoming": [booking_out(b) for b in upcoming if b is not current][:10],
    }


def find_free_rooms(db: Session, start: datetime, end: datetime, min_capacity: int = 1,
                    facilities: list[str] | None = None) -> list[MeetingRoom]:
    rooms = db.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True),
                                                 MeetingRoom.capacity >= min_capacity)
                       .order_by(MeetingRoom.capacity)).all()
    busy = set(db.scalars(select(RoomBooking.room_id).where(
        RoomBooking.status == "confirmed", RoomBooking.start_at < end, RoomBooking.end_at > start)))
    wanted = [f.lower() for f in (facilities or []) if f]
    out = []
    for r in rooms:
        if r.id in busy:
            continue
        have = " ".join(x.lower() for x in (r.facilities or []))
        if all(w in have for w in wanted):
            out.append(r)
    return out


def next_free_slot(db: Session, room_id: int, start: datetime, duration: timedelta,
                   exclude: int | None = None, horizon_days: int = 14) -> datetime | None:
    """Earliest start >= `start` at which the room is free for `duration` (active bookings only).

    Bookings are half-open intervals [start, end), so a slot may begin exactly when another ends.
    """
    t = max(start, now_utc().replace(second=0, microsecond=0))
    limit = start + timedelta(days=horizon_days)
    while t < limit:
        stmt = (select(RoomBooking).where(RoomBooking.room_id == room_id, RoomBooking.status == "confirmed",
                                          RoomBooking.start_at < t + duration, RoomBooking.end_at > t)
                .order_by(RoomBooking.end_at.desc()))
        if exclude:
            stmt = stmt.where(RoomBooking.id != exclude)
        blocking = db.scalars(stmt).first()
        if not blocking:
            return t
        t = blocking.end_at
    return None
