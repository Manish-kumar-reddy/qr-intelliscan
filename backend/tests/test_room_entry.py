"""Cinema-style room entry: tickets, door verification (server clock), exits, end early, logs, operators."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import RoomBooking, RoomEntryEvent, User
from app.security import hash_password

from .conftest import login


@pytest.fixture(scope="module")
def rooms(client, admin):
    out = []
    for n in ("E-1", "E-2"):
        r = client.post("/api/rooms", headers=admin, json={"name": f"Entry Room {n}", "room_number": n, "floor": "4",
                                                           "capacity": 8, "facilities": []})
        assert r.status_code == 201, r.text
        out.append(r.json())
    return out


def book(client, h, room, start, end, purpose="Design review"):
    r = client.post("/api/rooms/bookings", headers=h, json={"room_id": room["id"], "purpose": purpose,
                                                            "start_at": start, "end_at": end})
    assert r.status_code == 201, r.text
    return r.json()


def ticket(client, h, bid):
    r = client.get(f"/api/room-entry/bookings/{bid}/ticket", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def verify(client, h, room, payload, **kw):
    r = client.post("/api/room-entry/verify", headers=h, json={"room_id": room["id"], "payload": payload, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def events(bid):
    with SessionLocal() as db:
        return db.scalar(select(func.count(RoomEntryEvent.id)).where(RoomEntryEvent.booking_id == bid))


def test_ticket_qr_has_no_personal_data(client, trainer, rooms, freeze):
    freeze("2031-03-03 09:00")
    b = book(client, trainer, rooms[0], "2031-03-03T10:00", "2031-03-03T11:00")
    assert b["has_ticket"] is True and b["can_end_early"] is False
    t = ticket(client, trainer, b["id"])
    assert t["state"] == "not_started" and t["qr"].startswith("data:image/png;base64,")
    url = t["ticket_url"]
    assert url.startswith("https://intelliscan.test/t/")
    token = url.rsplit("/", 1)[1]
    assert len(token) >= 32 and "Trainer" not in url and "Design" not in url and str(b["id"]) not in token
    # the same token on every view (until reissued)
    assert ticket(client, trainer, b["id"])["ticket_url"] == url


def test_valid_early_expired_and_reentry(client, trainer, admin, rooms, freeze):
    freeze("2031-03-04 09:00")
    b = book(client, trainer, rooms[0], "2031-03-04T10:00", "2031-03-04T11:00")
    url = ticket(client, trainer, b["id"])["ticket_url"]

    freeze("2031-03-04 09:59")
    r = verify(client, admin, rooms[0], url)
    assert not r["granted"] and r["reason"] == "not_started" and "10:00 AM" in r["message"]

    freeze("2031-03-04 10:00")
    r = verify(client, admin, rooms[0], url)
    assert r["granted"] and r["title"] == "Access granted"
    assert r["owner"]["name"] and r["owner"]["role"] == "trainer"
    assert r["booking"]["remaining_s"] == 3600 and r["room"]["room_number"] == "E-1"

    # a double read within a few seconds is one scan, not a second log entry
    n = events(b["id"])
    again = verify(client, admin, rooms[0], url)
    assert again["granted"] and again["duplicate"] is True and events(b["id"]) == n

    # re-entry later is allowed (the ticket is not used up), any number of times
    for t in ("2031-03-04 10:20", "2031-03-04 10:40", "2031-03-04 10:59"):
        freeze(t)
        assert verify(client, admin, rooms[0], url)["granted"]

    freeze("2031-03-04 11:00")                     # end time is exclusive
    r = verify(client, admin, rooms[0], url)
    assert r["reason"] == "expired" and not r["granted"]
    # an expired ticket is not reissued or downloadable
    assert client.get(f"/api/room-entry/bookings/{b['id']}/ticket.png", headers=trainer).status_code == 409
    assert ticket(client, trainer, b["id"])["qr"] is None


def test_wrong_room_cancelled_forged_and_other_codes(client, trainer, admin, rooms, freeze, employee):
    freeze("2031-03-05 09:00")
    b = book(client, trainer, rooms[0], "2031-03-05T10:00", "2031-03-05T11:00")
    url = ticket(client, trainer, b["id"])["ticket_url"]
    freeze("2031-03-05 10:10")
    r = verify(client, admin, rooms[1], url)
    assert r["reason"] == "wrong_room" and "Entry Room E-1" in r["message"]

    forged = url[:-6] + ("AAAAAA" if not url.endswith("AAAAAA") else "BBBBBB")
    r = verify(client, admin, rooms[0], forged)
    assert r["reason"] == "invalid" and r["owner"] is None and r["booking"] is None

    me = client.get("/api/auth/me", headers=employee).json()
    emp_qr = f"https://intelliscan.test/e/{me['employee']['qr_token']}"
    assert verify(client, admin, rooms[0], emp_qr)["reason"] == "not_a_ticket"
    assert verify(client, admin, rooms[0], "hello world")["reason"] == "not_a_ticket"

    freeze("2031-03-05 09:00")
    assert client.post(f"/api/rooms/bookings/{b['id']}/cancel", headers=trainer).status_code == 200
    freeze("2031-03-05 10:20")
    assert verify(client, admin, rooms[0], url)["reason"] == "cancelled"


def test_modified_booking_is_followed(client, trainer, admin, rooms, freeze):
    freeze("2031-03-06 09:00")
    b = book(client, trainer, rooms[0], "2031-03-06T10:00", "2031-03-06T11:00")
    url = ticket(client, trainer, b["id"])["ticket_url"]
    r = client.put(f"/api/rooms/bookings/{b['id']}", headers=trainer, json={
        "room_id": rooms[1]["id"], "purpose": "Moved", "start_at": "2031-03-06T12:00", "end_at": "2031-03-06T13:00"})
    assert r.status_code == 200, r.text
    freeze("2031-03-06 10:30")
    assert verify(client, admin, rooms[1], url)["reason"] == "not_started"
    freeze("2031-03-06 12:30")
    assert verify(client, admin, rooms[0], url)["reason"] == "wrong_room"
    assert verify(client, admin, rooms[1], url)["granted"]


def test_extension_conflict_keeps_ticket(client, trainer, admin, rooms, freeze):
    freeze("2031-03-07 09:00")
    a = book(client, trainer, rooms[0], "2031-03-07T10:00", "2031-03-07T11:00")
    book(client, admin, rooms[0], "2031-03-07T11:00", "2031-03-07T12:00", purpose="Next team")
    url = ticket(client, trainer, a["id"])["ticket_url"]
    r = client.put(f"/api/rooms/bookings/{a['id']}", headers=trainer, json={
        "room_id": rooms[0]["id"], "purpose": "Design review", "start_at": "2031-03-07T10:00",
        "end_at": "2031-03-07T11:30"})
    assert r.status_code == 409 and r.json()["reason"] == "overlap"
    freeze("2031-03-07 10:59")
    assert verify(client, admin, rooms[0], url)["granted"]
    freeze("2031-03-07 11:10")
    assert verify(client, admin, rooms[0], url)["reason"] == "expired"


def test_reissue_revokes_old_ticket(client, trainer, admin, rooms, freeze):
    freeze("2031-03-08 09:00")
    b = book(client, trainer, rooms[0], "2031-03-08T10:00", "2031-03-08T11:00")
    old = ticket(client, trainer, b["id"])["ticket_url"]
    r = client.post(f"/api/room-entry/bookings/{b['id']}/ticket/reissue", headers=trainer)
    assert r.status_code == 200
    new = r.json()["ticket_url"]
    assert new != old
    freeze("2031-03-08 10:05")
    assert verify(client, admin, rooms[0], old)["reason"] == "revoked"
    assert verify(client, admin, rooms[0], new)["granted"]
    info = client.get(f"/api/room-entry/tickets/{old.rsplit('/', 1)[1]}", headers=trainer)
    assert info.status_code == 404 and info.json()["reason"] == "revoked"


def test_end_early_releases_room_and_exit_never_refused(client, trainer, admin, rooms, freeze):
    freeze("2031-03-09 09:00")
    b = book(client, trainer, rooms[0], "2031-03-09T10:00", "2031-03-09T12:00")
    url = ticket(client, trainer, b["id"])["ticket_url"]
    r = client.post(f"/api/rooms/bookings/{b['id']}/end", headers=trainer)
    assert r.status_code == 409 and r.json()["reason"] == "not_started"     # cancel instead

    freeze("2031-03-09 10:15")
    assert verify(client, admin, rooms[0], url)["granted"]
    ex = client.post("/api/room-entry/exit", headers=admin, json={"room_id": rooms[0]["id"], "booking_id": b["id"]})
    assert ex.status_code == 200 and ex.json()["kind"] == "exit" and ex.json()["result"] == "recorded"
    freeze("2031-03-09 10:20")
    assert verify(client, admin, rooms[0], url)["granted"]               # temporary exit: re-entry allowed

    freeze("2031-03-09 10:30")
    r = client.post(f"/api/rooms/bookings/{b['id']}/end", headers=trainer)
    assert r.status_code == 200 and r.json()["ended_early_at"] and r.json()["can_manage"] is False
    assert verify(client, admin, rooms[0], url)["reason"] == "ended_early"
    t = ticket(client, trainer, b["id"])
    assert t["state"] == "ended_early" and t["qr"] is None
    kinds = [h["kind"] for h in t["history"]]
    assert kinds.count("exit") == 1 and kinds.count("entry") >= 3
    # the room is free from now: someone else can book the rest of the slot
    freeze("2031-03-09 10:31")
    book(client, admin, rooms[0], "2031-03-09T10:40", "2031-03-09T11:40", purpose="Walk-in")
    # leaving is still recorded after the booking ended, with or without a ticket
    for body in ({"payload": url}, {}):
        ex = client.post("/api/room-entry/exit", headers=admin, json={"room_id": rooms[0]["id"], **body})
        assert ex.status_code == 200 and ex.json()["result"] == "recorded"
    # a finished booking cannot be ended, modified or cancelled again
    assert client.post(f"/api/rooms/bookings/{b['id']}/end", headers=trainer).status_code == 409
    assert client.post(f"/api/rooms/bookings/{b['id']}/cancel", headers=trainer).status_code == 409


def test_operator_permissions(client, trainer, admin, employee, intern, rooms, freeze):
    freeze("2031-03-10 09:00")
    b = book(client, trainer, rooms[0], "2031-03-10T10:00", "2031-03-10T11:00")
    url = ticket(client, trainer, b["id"])["ticket_url"]
    freeze("2031-03-10 10:10")
    for h in (employee, intern):
        r = client.post("/api/room-entry/verify", headers=h, json={"room_id": rooms[0]["id"], "payload": url})
        assert r.status_code == 403 and r.json()["reason"] == "not_operator"
        assert client.post("/api/room-entry/exit", headers=h, json={"room_id": rooms[0]["id"]}).status_code == 403
        assert client.get("/api/room-entry/access", headers=h).json()["can_operate"] is False
        # other people cannot open someone's ticket
        assert client.get(f"/api/room-entry/bookings/{b['id']}/ticket", headers=h).status_code == 403
    assert client.put("/api/room-entry/operators", headers=trainer, json={"user_ids": []}).status_code == 403
    me = client.get("/api/auth/me", headers=employee).json()
    assert me["room_operator"] is False
    # an intern account cannot be made an operator
    iid = client.get("/api/auth/me", headers=intern).json()["id"]
    assert client.put("/api/room-entry/operators", headers=admin, json={"user_ids": [iid]}).status_code == 422
    r = client.put("/api/room-entry/operators", headers=admin, json={"user_ids": [me["id"]]})
    assert r.status_code == 200 and me["id"] in r.json()["assigned"]
    try:
        assert client.get("/api/auth/me", headers=employee).json()["room_operator"] is True
        assert verify(client, employee, rooms[0], url)["granted"]
        # an operator sees their own scans only; the ticket shows full details to operators
        logs = client.get("/api/room-entry/logs", headers=employee).json()["items"]
        assert logs and all(i["operator"] == me["full_name"] for i in logs)
        info = client.get(f"/api/room-entry/tickets/{url.rsplit('/', 1)[1]}", headers=employee).json()
        assert info["purpose"] == "Design review" and info["state"] == "active"
    finally:
        assert client.put("/api/room-entry/operators", headers=admin, json={"user_ids": []}).status_code == 200
    # a non-operator scanning a ticket in the general scanner sees room and time only
    info = client.get(f"/api/room-entry/tickets/{url.rsplit('/', 1)[1]}", headers=employee).json()
    assert info["purpose"] is None and info["owner"] is None and info["room"]["room_number"] == "E-1"
    res = client.post("/api/qr/resolve", headers=employee, json={"payload": url}).json()
    assert res["type"] == "ticket" and res["path"].startswith("/t/")


def test_owner_deactivated(client, admin, rooms, freeze):
    with SessionLocal() as db:
        u = User(username="entry_trainer2", full_name="Second Trainer", role="trainer",
                 password_hash=hash_password("Demo12345"), is_active=True)
        db.add(u)
        db.commit()
        uid = u.id
    h = login(client, "entry_trainer2")
    freeze("2031-03-11 09:00")
    b = book(client, h, rooms[1], "2031-03-11T10:00", "2031-03-11T11:00")
    url = ticket(client, h, b["id"])["ticket_url"]
    # only the owner (or an admin) can see the ticket: the demo trainer cannot
    assert client.get(f"/api/room-entry/bookings/{b['id']}/ticket", headers=login(client, "trainer")).status_code == 403
    assert client.get(f"/api/room-entry/bookings/{b['id']}/ticket", headers=admin).status_code == 200
    with SessionLocal() as db:
        db.get(User, uid).is_active = False
        db.commit()
    freeze("2031-03-11 10:10")
    assert verify(client, admin, rooms[1], url)["reason"] == "owner_inactive"


def test_ticket_files_and_concurrent_scans(client, trainer, admin, rooms, freeze):
    freeze("2031-03-12 09:00")
    b = book(client, trainer, rooms[1], "2031-03-12T10:00", "2031-03-12T11:00")
    png = client.get(f"/api/room-entry/bookings/{b['id']}/ticket.png", headers=trainer)
    assert png.status_code == 200 and png.content[:8] == b"\x89PNG\r\n\x1a\n"
    pdf = client.get(f"/api/room-entry/bookings/{b['id']}/ticket.pdf", headers=trainer)
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    url = ticket(client, trainer, b["id"])["ticket_url"]
    freeze("2031-03-12 10:05")
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: client.post("/api/room-entry/verify", headers=admin, json={
            "room_id": rooms[1]["id"], "payload": url, "source": "scanner"}), range(4)))
    assert all(r.status_code == 200 and r.json()["granted"] for r in results)


def test_logs_filters_and_csv(client, admin, rooms):
    r = client.get("/api/room-entry/logs", headers=admin, params={"room_id": rooms[0]["id"], "result": "denied"})
    items = r.json()["items"]
    assert items and all(i["result"] == "denied" and i["room"].startswith("Entry Room E-1") for i in items)
    assert "not proof" in r.json()["note"]
    r = client.get("/api/room-entry/logs", headers=admin, params={"date_from": "2031-03-09", "date_to": "2031-03-09",
                                                                  "kind": "exit"})
    assert r.json()["items"] and all(i["kind"] == "exit" for i in r.json()["items"])
    assert client.get("/api/room-entry/logs", headers=admin, params={"date_from": "bad"}).status_code == 422
    csv = client.get("/api/room-entry/logs.csv", headers=admin, params={"room_id": rooms[0]["id"]})
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    text = csv.content.decode("utf-8-sig")
    assert text.startswith("Time (IST),Event,Result") and "not proof of physical occupancy" in text
    # tokens are never written to the log
    with SessionLocal() as db:
        toks = [t for t in db.scalars(select(RoomBooking.ticket_token)) if t]
    assert toks and not any(t in text for t in toks)
