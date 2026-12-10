import pytest
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.models import RoomBooking
from app.utils import parse_to_utc


@pytest.fixture(scope="module")
def room(client, admin):
    r = client.post("/api/rooms", headers=admin, json={"name": "Test Room", "room_number": "T-1", "floor": "9",
                                                       "capacity": 6, "facilities": ["Projector"]})
    assert r.status_code == 201
    return r.json()


def book(client, h, room, start, end, **kw):
    return client.post("/api/rooms/bookings", headers=h, json={"room_id": room["id"], "purpose": "Sync",
                                                               "start_at": start, "end_at": end, **kw})


def test_booking_and_overlap(client, admin, room):
    assert book(client, admin, room, "2030-05-06T10:00", "2030-05-06T11:00").status_code == 201
    clash = book(client, admin, room, "2030-05-06T10:30", "2030-05-06T11:30")
    assert clash.status_code == 409 and clash.json()["reason"] == "overlap"
    inside = book(client, admin, room, "2030-05-06T10:15", "2030-05-06T10:45")
    assert inside.status_code == 409
    adjacent = book(client, admin, room, "2030-05-06T11:00", "2030-05-06T12:00")
    assert adjacent.status_code == 201


def test_cancel_frees_slot(client, admin, room):
    b = book(client, admin, room, "2030-05-07T10:00", "2030-05-07T11:00").json()
    assert client.post(f"/api/rooms/bookings/{b['id']}/cancel", headers=admin).status_code == 200
    assert book(client, admin, room, "2030-05-07T10:00", "2030-05-07T11:00").status_code == 201


def test_invalid_intervals(client, admin, room):
    assert book(client, admin, room, "2030-05-08T11:00", "2030-05-08T10:00").status_code == 422
    assert book(client, admin, room, "2020-05-08T10:00", "2020-05-08T11:00").status_code == 422
    assert book(client, admin, room, "2030-05-08T10:00", "2030-05-08T11:00", attendees=50).status_code == 422


def test_database_trigger_blocks_overlap(client, admin, room):
    book(client, admin, room, "2030-06-01T10:00", "2030-06-01T11:00")
    with SessionLocal() as db:
        db.add(RoomBooking(room_id=room["id"], purpose="race", start_at=parse_to_utc("2030-06-01T10:30"),
                           end_at=parse_to_utc("2030-06-01T11:30"), created_by=1))
        with pytest.raises(IntegrityError):
            db.commit()


def test_non_admin_can_view_not_book(client, employee, room):
    r = client.get(f"/api/rooms/by-token/{room['qr_token']}", headers=employee)
    assert r.status_code == 200 and r.json()["status"]["state"] in ("available", "reserved", "occupied")
    assert book(client, employee, room, "2030-07-01T10:00", "2030-07-01T11:00").status_code == 403


def test_live_status_occupied(client, admin, room, freeze):
    freeze("2030-05-06 10:20")
    s = client.get(f"/api/rooms/{room['id']}", headers=admin).json()["status"]
    assert s["state"] == "occupied"
    assert s["next_available_at"] == "2030-05-06T06:30:00Z"  # 12:00 IST after back-to-back bookings


def test_availability_search(client, admin, room):
    free = client.get("/api/rooms/availability", headers=admin,
                      params={"start": "2030-05-06T10:00", "end": "2030-05-06T10:30", "capacity": 2}).json()
    assert room["id"] not in [r["id"] for r in free]
