"""Cinema-style meeting-room tickets and door verification.

A ticket QR holds only `<site>/t/<token>`: an unguessable random token, no names or booking details. Every scan is
checked on the server, against the booking as it is *now* (room, times, status) and the server clock, so a modified,
cancelled or ended booking is reflected immediately and the scanning device's clock is never trusted.

A granted scan is a digital authorisation only: it does not unlock anything, it does not prove who is holding the
ticket (the operator compares the owner details shown on screen) and it is not proof that anyone is inside the room.
Leaving the room never needs a ticket. Re-entry is allowed any number of times until the booking ends.
"""
from __future__ import annotations

import hashlib
import io
import secrets
from datetime import datetime, timedelta

from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import RoomBooking, RoomEntryEvent, User
from ..utils import extract_token, get_setting, iso_utc, now_utc, to_local
from .id_cards import _fit, _font, card_logo, qr_png

DEDUP_SECONDS = 5          # the same ticket at the same door by the same operator within this window = one scan

REASONS = {
    "granted": "Access granted",
    "not_a_ticket": "Not a booking ticket",
    "invalid": "Invalid ticket",
    "revoked": "Ticket replaced",
    "cancelled": "Booking cancelled",
    "ended_early": "Meeting ended early",
    "wrong_room": "Wrong room",
    "owner_inactive": "Account deactivated",
    "not_started": "Booking not started",
    "expired": "Booking expired",
    "room_inactive": "Room unavailable",
    "exit": "Exit recorded",
    "reissued": "Ticket reissued",
}


def new_ticket_token() -> str:
    return secrets.token_urlsafe(24)          # 192 random bits


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:32]


def ticket_token_from(payload: str) -> str | None:
    """The ticket token in a scanned payload (/t/<token> URL or the bare token), else None."""
    value = (payload or "").strip()
    if not value or len(value) > 500:
        return None
    path = value.split("?")[0].split("#")[0].rstrip("/")
    parts = path.split("/")
    if len(parts) >= 2:
        if parts[-2] != "t":
            return None
        token = parts[-1]
    else:
        token = extract_token(value)
    if not (16 <= len(token) <= 64) or not all(c.isalnum() or c in "-_" for c in token):
        return None
    return token


def state(b: RoomBooking, at: datetime | None = None) -> str:
    """cancelled | ended_early | not_started | active | expired (by the server clock)."""
    at = at or now_utc()
    if b.status == "cancelled":
        return "cancelled"
    if b.ended_early_at is not None:
        return "ended_early"
    if at < b.start_at:
        return "not_started"
    if at >= b.end_at:
        return "expired"
    return "active"


def usable(b: RoomBooking) -> bool:
    return state(b) in ("not_started", "active")


def ensure_token(db: Session, b: RoomBooking) -> str:
    """Issue the ticket token on first use (bookings made before tickets existed have none)."""
    if not b.ticket_token:
        b.ticket_token = new_ticket_token()
        db.flush()
    return b.ticket_token


def reissue(db: Session, b: RoomBooking, actor: User) -> str:
    """Replace the ticket token: every earlier copy of the QR stops working (reported as 'Ticket replaced')."""
    old = b.ticket_token
    b.ticket_token = new_ticket_token()
    if old:
        db.add(RoomEntryEvent(room_id=b.room_id, booking_id=b.id, owner_id=b.created_by, operator_id=actor.id,
                              kind="reissue", result="recorded", reason="reissued", token_hash=token_hash(old),
                              message=f"Ticket reissued by {actor.full_name}", source="manual"))
    db.flush()
    return b.ticket_token


def is_operator(db: Session, user: User) -> bool:
    """Admins and trainers, plus users an administrator assigned as room operators (Settings > Room entry)."""
    if user.role in ("admin", "trainer"):
        return True
    return user.id in set(get_setting(db, "room_operators") or [])


def owner_out(u: User | None, b: RoomBooking | None = None) -> dict | None:
    """What the door operator sees to check the holder's identity (no contact details)."""
    if u is None:
        return None
    from .uploads import upload_url
    e = u.employee
    return {"id": u.id, "name": u.full_name, "role": u.role, "username": u.username,
            "employee_code": e.employee_code if e else None, "designation": e.designation if e else None,
            "photo_url": upload_url(e.photo_path) if e and e.photo_path else None,
            "organizer": (b.organizer if b and b.organizer and b.organizer != u.full_name else None)}


def _local(dt: datetime, fmt: str) -> str:
    return to_local(dt).strftime(fmt)


def _deny_message(reason: str, b: RoomBooking | None, room) -> str:
    if reason == "not_a_ticket":
        return "This QR code is not a meeting-room booking ticket."
    if reason == "invalid":
        return "No booking matches this ticket. It may be forged, damaged or mistyped."
    if reason == "revoked":
        return "This ticket was replaced by a newer one. Ask the booking owner to show the current ticket."
    if b is None:
        return REASONS.get(reason, "Access denied")
    if reason == "cancelled":
        return "This booking was cancelled."
    if reason == "ended_early":
        return f"The meeting was ended early at {_local(b.ended_early_at, '%I:%M %p')} IST."
    if reason == "wrong_room":
        return f"This ticket is for {b.room.name} (Room {b.room.room_number}), not {room.name}."
    if reason == "owner_inactive":
        return "The account that made this booking is deactivated."
    if reason == "not_started":
        return f"The booking starts at {_local(b.start_at, '%I:%M %p')} IST on {_local(b.start_at, '%d %b %Y')}."
    if reason == "expired":
        return f"The booking ended at {_local(b.end_at, '%I:%M %p')} IST on {_local(b.end_at, '%d %b %Y')}."
    if reason == "room_inactive":
        return f"{room.name} is marked unavailable."
    return REASONS.get(reason, "Access denied")


def verify(db: Session, room, payload: str, operator: User, source: str = "camera") -> dict:
    """Validate a scanned ticket for entry into `room` and log the attempt. Order of checks: ticket format,
    authenticity, booking status, ended early, room, owner account, time window (server clock)."""
    now = now_utc()
    token = ticket_token_from(payload)
    th = token_hash(token) if token else None
    b = db.scalar(select(RoomBooking).where(RoomBooking.ticket_token == token)) if token else None

    # A duplicate read (the same ticket held in front of the camera, or a scanner double-read) is one scan.
    if th:
        last = db.scalar(select(RoomEntryEvent).where(
            RoomEntryEvent.token_hash == th, RoomEntryEvent.room_id == room.id, RoomEntryEvent.kind == "entry",
            RoomEntryEvent.operator_id == operator.id,
            RoomEntryEvent.created_at >= now - timedelta(seconds=DEDUP_SECONDS)).order_by(RoomEntryEvent.id.desc()))
        if last is not None:
            return {**result_out(last, now), "duplicate": True}

    if token is None:
        reason = "not_a_ticket"
    elif b is None:
        reason = "revoked" if db.scalar(select(RoomEntryEvent.id).where(
            RoomEntryEvent.kind == "reissue", RoomEntryEvent.token_hash == th).limit(1)) else "invalid"
    elif b.status == "cancelled":
        reason = "cancelled"
    elif b.ended_early_at is not None:
        reason = "ended_early"
    elif b.room_id != room.id:
        reason = "wrong_room"
    elif not b.creator or not b.creator.is_active:
        reason = "owner_inactive"
    elif not room.is_active:
        reason = "room_inactive"
    elif now < b.start_at:
        reason = "not_started"
    elif now >= b.end_at:
        reason = "expired"
    else:
        reason = "granted"

    ev = RoomEntryEvent(room_id=room.id, booking_id=b.id if b else None, owner_id=b.created_by if b else None,
                        operator_id=operator.id, kind="entry", result="granted" if reason == "granted" else "denied",
                        reason=reason, token_hash=th, source=source, created_at=now,
                        message=None if reason == "granted" else _deny_message(reason, b, room)[:300])
    db.add(ev)
    db.flush()
    return result_out(ev, now)


def record_exit(db: Session, room, operator: User, booking: RoomBooking | None, source: str = "manual") -> dict:
    """Exits are always recorded, never refused: leaving must not depend on a ticket or on the booking."""
    now = now_utc()
    ev = RoomEntryEvent(room_id=room.id, booking_id=booking.id if booking else None,
                        owner_id=booking.created_by if booking else None, operator_id=operator.id, kind="exit",
                        result="recorded", reason="exit", source=source, created_at=now,
                        message="Exit recorded by the door operator (not a physical sensor reading).")
    db.add(ev)
    db.flush()
    return result_out(ev, now)


def result_out(ev: RoomEntryEvent, now: datetime | None = None) -> dict:
    now = now or now_utc()
    b = ev.booking
    out = {
        "id": ev.id, "kind": ev.kind, "result": ev.result, "granted": ev.result == "granted", "reason": ev.reason,
        "title": "Access granted" if ev.result == "granted" else "Exit recorded" if ev.kind == "exit"
        else "Access denied",
        "reason_label": REASONS.get(ev.reason, ev.reason), "message": ev.message,
        "verified_at": iso_utc(ev.created_at), "server_now": iso_utc(now),
        "room": {"id": ev.room.id, "name": ev.room.name, "room_number": ev.room.room_number} if ev.room else None,
        "booking": None, "owner": None, "duplicate": False,
    }
    # Booking and owner details are shown only when the ticket is genuine (never for forged / replaced tickets).
    if b is not None:
        out["booking"] = {"id": b.id, "purpose": b.purpose, "start_at": iso_utc(b.start_at),
                          "end_at": iso_utc(b.end_at), "state": state(b, now),
                          "room_name": b.room.name if b.room else None,
                          "room_number": b.room.room_number if b.room else None,
                          "remaining_s": max(0, int((b.end_at - now).total_seconds())) if state(b, now) == "active"
                          else 0}
        out["owner"] = owner_out(b.creator, b)
    return out


def event_row(ev: RoomEntryEvent) -> dict:
    b = ev.booking
    return {
        "id": ev.id, "at": iso_utc(ev.created_at), "kind": ev.kind, "result": ev.result, "reason": ev.reason,
        "reason_label": REASONS.get(ev.reason, ev.reason), "message": ev.message, "source": ev.source,
        "room_id": ev.room_id, "room": f"{ev.room.name} · Room {ev.room.room_number}" if ev.room else None,
        "booking_id": ev.booking_id, "purpose": b.purpose if b else None,
        "owner": ev.owner.full_name if ev.owner else None,
        "operator": ev.operator.full_name if ev.operator else None,
    }


def booking_history(db: Session, b: RoomBooking) -> list[dict]:
    rows = db.scalars(select(RoomEntryEvent).where(RoomEntryEvent.booking_id == b.id)
                      .order_by(RoomEntryEvent.created_at.desc(), RoomEntryEvent.id.desc()).limit(200))
    return [event_row(ev) for ev in rows]


# --------------------------------------------------------------------------- printable ticket
TW, TH = 1000, 1560
NAVY, MUTED, LINE, BRAND = "#0B1530", "#5B6B8C", "#DCE3F0", "#4F46E5"


def ticket_image(b: RoomBooking, company, url: str) -> Image.Image:
    img = Image.new("RGB", (TW, TH), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, TW, 190], fill=NAVY)
    logo = card_logo(company)
    if logo is not None:
        lg = logo.convert("RGBA")
        lg.thumbnail((360, 100))
        img.paste(lg, (56, (190 - lg.height) // 2), lg)
    else:
        d.text((56, 70), company.name or "AI SAMRAT", font=_font(46), fill="white")
    tag = "MEETING ROOM TICKET"
    d.text((TW - 56 - d.textlength(tag, font=_font(26)), 82), tag, font=_font(26), fill="#C7D2FE")

    y = 240
    name, f = _fit(d, b.room.name, 64, TW - 112)
    d.text((56, y), name, font=f, fill=NAVY)
    y += 84
    floor = f" · Floor {b.room.floor}" if b.room.floor else ""
    d.text((56, y), f"Room {b.room.room_number}{floor}", font=_font(32), fill=MUTED)
    y += 70

    a, z = to_local(b.start_at), to_local(b.end_at)
    rows = [("Date", a.strftime("%A, %d %b %Y")), ("Time", f"{a:%I:%M %p} - {z:%I:%M %p} IST"),
            ("Purpose", b.purpose), ("Booked by", b.booked_by_name or (b.creator.full_name if b.creator else "—")),
            ("Booking ID", f"#{b.id}")]
    row_h = 66
    d.rounded_rectangle([56, y, TW - 56, y + row_h * len(rows)], radius=18, outline=LINE, width=3)
    for i, (k, v) in enumerate(rows):
        ry = y + i * row_h
        if i:
            d.line([59, ry, TW - 59, ry], fill=LINE, width=2)
        d.text((84, ry + 20), k, font=_font(26), fill=MUTED)
        text, fv = _fit(d, str(v), 30, TW - 112 - 280)
        d.text((330, ry + 18), text, font=fv, fill=NAVY)
    y += row_h * len(rows) + 30

    # perforation
    for x in range(56, TW - 56, 28):
        d.line([x, y, x + 14, y], fill=LINE, width=3)
    y += 30
    qr = Image.open(io.BytesIO(qr_png(url))).convert("RGB").resize((560, 560), Image.NEAREST)
    img.paste(qr, ((TW - 560) // 2, y))
    y += 580
    for line in ("Show this QR at the meeting-room door. Valid only during the booked time.",
                 "Re-entry is allowed until the booking ends. Leaving never needs a ticket.",
                 "The operator checks the booking owner's identity; this ticket alone is not ID."):
        d.text(((TW - d.textlength(line, font=_font(24))) // 2, y), line, font=_font(24), fill=MUTED)
        y += 36
    return img


def ticket_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def ticket_pdf(img: Image.Image) -> bytes:
    """A4 page with the ticket centred (printable)."""
    page = Image.new("RGB", (2480, 3508), "white")
    t = img.resize((int(TW * 1.9), int(TH * 1.9)), Image.LANCZOS)
    page.paste(t, ((2480 - t.width) // 2, 220))
    buf = io.BytesIO()
    page.save(buf, format="PDF", resolution=300)
    return buf.getvalue()

