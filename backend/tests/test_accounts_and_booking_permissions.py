"""Admin-controlled accounts and role-based meeting-room booking (admin + trainer)."""
import itertools
from concurrent.futures import ThreadPoolExecutor

import pytest

from .conftest import login

_seq = itertools.count(1)


# --------------------------------------------------------------------------- helpers
@pytest.fixture(scope="module")
def rooms(client, admin):
    out = []
    for name in ("Perm Room A", "Perm Room B"):
        r = client.post("/api/rooms", headers=admin, json={"name": name, "room_number": f"P-{name[-1]}",
                                                         "capacity": 10, "facilities": ["Whiteboard"]})
        assert r.status_code == 201, r.text
        out.append(r.json())
    return out


@pytest.fixture(scope="module")
def trainer2(client, admin):
    r = client.post("/api/users", headers=admin, json={"username": "coach.two", "full_name": "Coach Two",
                                                       "role": "trainer", "password": "Workshop-2031"})
    assert r.status_code == 201, r.text
    return login(client, "coach.two", "Workshop-2031")


def book(client, h, room, day, start, end, purpose="Training session"):
    # Naive times are IST; the API stores UTC.
    return client.post("/api/rooms/bookings", headers=h, json={
        "room_id": room["id"], "purpose": purpose, "start_at": f"{day}T{start}", "end_at": f"{day}T{end}"})


def uniq_day():
    """A distinct future weekday for each test so scenarios never interfere."""
    return f"2031-03-{10 + next(_seq):02d}"


# --------------------------------------------------------------------------- accounts
def test_no_public_registration_endpoint(client):
    for path in ("/api/auth/register", "/api/register", "/api/auth/signup"):
        assert client.post(path, json={"username": "x", "password": "Abcdefg123", "role": "admin"}).status_code in (404, 405)
    # Account creation requires an authenticated administrator.
    assert client.post("/api/users", json={"username": "intruder", "full_name": "In Truder", "role": "admin",
                                           "password": "Abcdefg123"}).status_code == 401


def test_only_admin_can_create_accounts(client, trainer, employee, student):
    body = {"username": "sneaky", "full_name": "Sneaky User", "role": "admin", "password": "Abcdefg123"}
    for h in (trainer, employee, student):
        assert client.post("/api/users", headers=h, json=body).status_code == 403


def test_admin_creates_employee_with_unique_id_and_qr_then_login(client, admin):
    r = client.post("/api/users", headers=admin, json={
        "username": "Priya.N", "full_name": "  Priya   Nair ", "email": "Priya.Nair@Example.com", "role": "employee",
        "password": "Onboard-2031", "designation": "QA Engineer", "department": "Quality"})
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["username"] == "priya.n" and u["full_name"] == "Priya Nair" and u["email"] == "priya.nair@example.com"
    emp = u["employee"]
    assert emp["employee_code"].startswith("AISEMP") and emp["designation"] == "QA Engineer"
    assert emp["qr_token"] and emp["qr_url"].endswith(f"/e/{emp['qr_token']}")
    png = client.get(emp["qr_image"])
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    # Public verification profile resolves through the new QR token.
    assert client.get(f"/api/public/employees/{emp['qr_token']}").json()["employee"]["full_name"] == "Priya Nair"
    # The new employee can sign in immediately and has an ID card.
    h = login(client, "priya.n", "Onboard-2031")
    assert client.get("/api/employees/me", headers=h).json()["employee_code"] == emp["employee_code"]

    # A second employee gets a different ID and QR token.
    r2 = client.post("/api/users", headers=admin, json={"username": "rahul.k", "full_name": "Rahul K",
                                                        "role": "employee", "password": "Onboard-2032"}).json()
    assert r2["employee"]["employee_code"] != emp["employee_code"]
    assert r2["employee"]["qr_token"] != emp["qr_token"]


def test_trainer_and_student_accounts_have_no_employee_record(client, admin):
    for role, name in (("trainer", "trainer.new"), ("student", "student.new")):
        u = client.post("/api/users", headers=admin, json={"username": name, "full_name": name.title(), "role": role,
                                                           "password": "Learning-2031"}).json()
        assert u["role"] == role and u["employee"] is None
        login(client, name, "Learning-2031")


def test_duplicate_accounts_rejected(client, admin):
    base = {"full_name": "Dup Person", "role": "student", "password": "Unique-pass-9"}
    assert client.post("/api/users", headers=admin, json={**base, "username": "dup.one", "email": "dup@example.com"}).status_code == 201
    r = client.post("/api/users", headers=admin, json={**base, "username": "DUP.ONE", "email": "other@example.com"})
    assert r.status_code == 409 and r.json()["field"] == "username"
    r = client.post("/api/users", headers=admin, json={**base, "username": "dup.two", "email": "DUP@Example.com"})
    assert r.status_code == 409 and r.json()["field"] == "email"


@pytest.mark.parametrize("password,why", [
    ("short1", "8 characters"), ("lettersonly", "letters and numbers"), ("12345678901", "letters and numbers"),
    ("password123", "commonly used"), ("weakuser1-pass", "username"),
])
def test_password_policy(client, admin, password, why):
    r = client.post("/api/users", headers=admin, json={"username": "weakuser1", "full_name": "Weak User",
                                                       "role": "student", "password": password})
    assert r.status_code == 422 and why in r.json()["detail"], r.text


def test_passwords_are_hashed_with_bcrypt(client, admin):
    from app.database import SessionLocal
    from app.models import User
    client.post("/api/users", headers=admin, json={"username": "hash.check", "full_name": "Hash Check",
                                                   "role": "student", "password": "Bcrypt-check-1"})
    with SessionLocal() as db:
        u = db.query(User).filter_by(username="hash.check").one()
        assert u.password_hash.startswith("$2") and "Bcrypt-check-1" not in u.password_hash


def test_admin_edits_resets_and_deactivates(client, admin):
    u = client.post("/api/users", headers=admin, json={"username": "edit.me", "full_name": "Edit Me", "role": "student",
                                                       "password": "Original-pass1"}).json()
    old = login(client, "edit.me", "Original-pass1")
    # Edit details and promote to employee -> employee ID + QR generated automatically.
    r = client.patch(f"/api/users/{u['id']}", headers=admin, json={"full_name": "Edited Name", "email": "edited@example.com",
                                                                   "role": "employee"})
    assert r.status_code == 200 and r.json()["employee"]["employee_code"].startswith("AISEMP")
    # Reset password -> old sessions are signed out, new password works.
    assert client.post(f"/api/users/{u['id']}/reset-password", headers=admin,
                       json={"new_password": "Replaced-pass2"}).status_code == 200
    assert client.get("/api/auth/me", headers=old).status_code == 401
    fresh = login(client, "edit.me", "Replaced-pass2")
    # Deactivate -> cannot sign in and existing tokens stop working.
    assert client.patch(f"/api/users/{u['id']}", headers=admin, json={"is_active": False}).status_code == 200
    assert client.get("/api/auth/me", headers=fresh).status_code == 401
    assert client.post("/api/auth/login", json={"username": "edit.me", "password": "Replaced-pass2"}).status_code == 403


def test_last_admin_cannot_be_removed(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.patch(f"/api/users/{me['id']}", headers=admin, json={"role": "trainer"}).status_code == 400
    assert client.patch(f"/api/users/{me['id']}", headers=admin, json={"is_active": False}).status_code == 400


def test_user_changes_own_password(client, admin):
    client.post("/api/users", headers=admin, json={"username": "self.serve", "full_name": "Self Serve", "role": "trainer",
                                                   "password": "First-pass-11"})
    h = login(client, "self.serve", "First-pass-11")
    other_device = login(client, "self.serve", "First-pass-11")
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "wrong-pass-1",
                                                                     "new_password": "Second-pass-22"}).status_code == 400
    assert client.post("/api/auth/change-password", headers=h, json={"current_password": "First-pass-11",
                                                                     "new_password": "First-pass-11"}).status_code == 422
    r = client.post("/api/auth/change-password", headers=h, json={"current_password": "First-pass-11",
                                                                  "new_password": "Second-pass-22"})
    assert r.status_code == 200
    new_h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=new_h).status_code == 200        # current session continues
    assert client.get("/api/auth/me", headers=other_device).status_code == 401  # other sessions are signed out
    assert client.get("/api/auth/me", headers=h).status_code == 401
    login(client, "self.serve", "Second-pass-22")
    assert client.post("/api/auth/login", json={"username": "self.serve", "password": "First-pass-11"}).status_code == 401


# --------------------------------------------------------------------------- booking scenarios
def test_scenarios_overlap_back_to_back_other_room_cancel(client, trainer, rooms):
    a, b = rooms
    day = uniq_day()
    # 1. 10:00-11:00 succeeds (as a trainer).
    r1 = book(client, trainer, a, day, "10:00", "11:00")
    assert r1.status_code == 201, r1.text
    assert r1.json()["start_at"] == f"{day}T04:30:00Z"  # 10:00 IST == 04:30 UTC
    # 2. 10:30-11:30 overlaps -> 409 naming the conflict and suggesting 11:00-12:00.
    r2 = book(client, trainer, a, day, "10:30", "11:30")
    assert r2.status_code == 409
    j = r2.json()
    assert j["reason"] == "overlap" and j["conflict"]["id"] == r1.json()["id"]
    assert "10:00 AM – 11:00 AM IST" in j["detail"]
    assert j["next_available"] == {"room_id": a["id"], "start_at": f"{day}T05:30:00Z", "end_at": f"{day}T06:30:00Z"}
    assert b["id"] in [x["id"] for x in j["alternative_rooms"]]
    # 3. Back-to-back 11:00-12:00 succeeds (intervals are half-open).
    r3 = book(client, trainer, a, day, "11:00", "12:00")
    assert r3.status_code == 201, r3.text
    # A 09:00-10:00 slot that ends exactly when the first one starts also succeeds.
    assert book(client, trainer, a, day, "09:00", "10:00").status_code == 201
    # 4. Another room at 10:00-11:00 succeeds.
    assert book(client, trainer, b, day, "10:00", "11:00").status_code == 201
    # 5. Cancel and re-book the same slot.
    assert client.post(f"/api/rooms/bookings/{r1.json()['id']}/cancel", headers=trainer).status_code == 200
    again = book(client, trainer, a, day, "10:00", "11:00")
    assert again.status_code == 201, again.text
    # Cancelled bookings no longer appear in the active schedule.
    sched = client.get("/api/rooms/bookings", headers=trainer, params={"room_id": a["id"], "start": f"{day}T00:00",
                                                                       "end": f"{day}T23:59"}).json()
    assert r1.json()["id"] not in [x["id"] for x in sched] and again.json()["id"] in [x["id"] for x in sched]


def test_expired_bookings_do_not_block(client, admin, rooms, freeze):
    a = rooms[0]
    freeze("2031-04-01 08:00")
    past = book(client, admin, a, "2031-04-01", "09:00", "10:00", "Morning standup")
    assert past.status_code == 201
    freeze("2031-04-01 12:00")  # that booking has now ended
    s = client.get(f"/api/rooms/{a['id']}", headers=admin).json()["status"]
    assert s["state"] == "available" and s["current_booking"] is None
    assert book(client, admin, a, "2031-04-01", "13:00", "14:00").status_code == 201
    assert book(client, admin, a, "2031-04-02", "09:00", "10:00").status_code == 201  # same hour, next day
    # Ended bookings can no longer be modified or cancelled.
    assert client.post(f"/api/rooms/bookings/{past.json()['id']}/cancel", headers=admin).status_code == 409


def test_room_status_matches_bookings(client, trainer, rooms, freeze):
    a = rooms[1]
    freeze("2031-04-07 09:50")
    assert book(client, trainer, a, "2031-04-07", "10:00", "11:00").status_code == 201
    assert client.get(f"/api/rooms/{a['id']}", headers=trainer).json()["status"]["state"] == "reserved"
    freeze("2031-04-07 10:30")
    st = client.get(f"/api/rooms/{a['id']}", headers=trainer).json()["status"]
    assert st["state"] == "occupied" and st["next_available_at"] == "2031-04-07T05:30:00Z"
    freeze("2031-04-07 11:00")
    assert client.get(f"/api/rooms/{a['id']}", headers=trainer).json()["status"]["state"] == "available"


def test_simultaneous_requests_cannot_double_book(client, trainer, admin, rooms):
    a = rooms[0]
    day = uniq_day()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: book(client, trainer if i % 2 else admin, a, day, "15:00", "16:00",
                                               f"Race {i}").status_code, range(8)))
    assert results.count(201) == 1 and results.count(409) == 7, results
    sched = client.get("/api/rooms/bookings", headers=admin, params={"room_id": a["id"], "start": f"{day}T00:00",
                                                                     "end": f"{day}T23:59"}).json()
    assert len(sched) == 1


# --------------------------------------------------------------------------- permissions
def test_employees_and_students_cannot_book(client, employee, student, admin, rooms):
    day = uniq_day()
    for h in (employee, student):
        assert book(client, h, rooms[0], day, "10:00", "11:00").status_code == 403
        assert client.post("/api/rooms/ai/find", headers=h, json={"query": "room for 4 tomorrow 3pm"}).status_code == 403
        assert client.get("/api/rooms/bookings/mine", headers=h).status_code == 403
        assert client.get("/api/rooms", headers=h).status_code == 200            # can view availability
        assert client.get("/api/rooms/bookings", headers=h).status_code == 200   # and the schedule
    b = book(client, admin, rooms[0], day, "10:00", "11:00").json()
    for h in (employee, student):
        assert client.put(f"/api/rooms/bookings/{b['id']}", headers=h, json={
            "room_id": rooms[0]["id"], "purpose": "Hijack", "start_at": f"{day}T12:00", "end_at": f"{day}T13:00"}).status_code == 403
        assert client.post(f"/api/rooms/bookings/{b['id']}/cancel", headers=h).status_code == 403


def test_trainers_cannot_manage_rooms(client, trainer, rooms):
    assert client.post("/api/rooms", headers=trainer, json={"name": "Nope", "room_number": "X-1", "capacity": 2}).status_code == 403
    assert client.put(f"/api/rooms/{rooms[0]['id']}", headers=trainer, json={
        "name": "Renamed", "room_number": "P-A", "capacity": 3}).status_code == 403
    assert client.post(f"/api/rooms/{rooms[0]['id']}/regenerate-qr", headers=trainer).status_code == 403


def test_trainer_manages_only_own_bookings(client, admin, trainer, trainer2, rooms):
    a = rooms[0]
    day = uniq_day()
    mine = book(client, trainer, a, day, "10:00", "11:00", "My workshop").json()
    theirs = book(client, trainer2, a, day, "13:00", "14:00", "Their workshop").json()
    admins = book(client, admin, a, day, "15:00", "16:00", "Admin meeting").json()

    # Name and role of the booker are recorded.
    assert mine["booked_by"] == "Demo Trainer" and mine["booked_by_role"] == "trainer"
    assert admins["booked_by_role"] == "admin" and mine["can_manage"] and mine["is_mine"]

    # Trainer modifies and cancels their own booking.
    upd = client.put(f"/api/rooms/bookings/{mine['id']}", headers=trainer, json={
        "room_id": a["id"], "purpose": "My workshop (extended)", "start_at": f"{day}T10:00", "end_at": f"{day}T11:30"})
    assert upd.status_code == 200 and upd.json()["end_at"] == f"{day}T06:00:00Z"
    # Moving it onto another trainer's slot is rejected as an overlap.
    clash = client.put(f"/api/rooms/bookings/{mine['id']}", headers=trainer, json={
        "room_id": a["id"], "purpose": "Overlap attempt", "start_at": f"{day}T13:30", "end_at": f"{day}T14:30"})
    assert clash.status_code == 409 and clash.json()["conflict"]["id"] == theirs["id"]

    # ...but cannot touch other users' bookings.
    for other in (theirs, admins):
        r = client.put(f"/api/rooms/bookings/{other['id']}", headers=trainer, json={
            "room_id": a["id"], "purpose": "Hijack", "start_at": f"{day}T17:00", "end_at": f"{day}T18:00"})
        assert r.status_code == 403 and r.json()["reason"] == "not_owner"
        assert client.post(f"/api/rooms/bookings/{other['id']}/cancel", headers=trainer).status_code == 403

    # The schedule tells each viewer what they may manage.
    view = {b["id"]: b for b in client.get("/api/rooms/bookings", headers=trainer, params={
        "room_id": a["id"], "start": f"{day}T00:00", "end": f"{day}T23:59"}).json()}
    assert view[mine["id"]]["can_manage"] and not view[theirs["id"]]["can_manage"] and not view[admins["id"]]["can_manage"]

    # Admin can modify and cancel anyone's booking.
    assert client.put(f"/api/rooms/bookings/{theirs['id']}", headers=admin, json={
        "room_id": a["id"], "purpose": "Moved by admin", "start_at": f"{day}T16:00", "end_at": f"{day}T17:00"}).status_code == 200
    cancelled = client.post(f"/api/rooms/bookings/{mine['id']}/cancel", headers=admin).json()
    assert cancelled["status"] == "cancelled" and cancelled["cancelled_by"] == "Demo Admin"

    # Booking history for the trainer.
    hist = client.get("/api/rooms/bookings/mine", headers=trainer, params={"scope": "cancelled"}).json()
    assert mine["id"] in [b["id"] for b in hist["items"]] and hist["counts"]["cancelled"] >= 1

    # Audit trail records create, update and cancel with the actor's role.
    acts = client.get("/api/activity", headers=admin, params={"limit": 200}).json()
    items = acts["items"] if isinstance(acts, dict) else acts
    texts = [x.get("message") or x.get("summary") or "" for x in items]
    assert any("Demo Trainer (trainer) booked" in t for t in texts)
    assert any("Demo Trainer (trainer) modified" in t for t in texts)
    assert any("Demo Admin (admin) cancelled" in t and "booked by Demo Trainer" in t for t in texts)


def test_trainer_can_use_ai_room_search(client, trainer):
    # AI is disabled in tests: the trainer is authorised (503 = provider unavailable), not forbidden.
    assert client.post("/api/rooms/ai/find", headers=trainer, json={"query": "room for 6 tomorrow 2pm"}).status_code == 503
    assert client.post("/api/ai/assistant", headers=trainer, json={"message": "find a room tomorrow"}).status_code == 503


def test_inactive_room_cannot_be_booked(client, admin, trainer):
    r = client.post("/api/rooms", headers=admin, json={"name": "Closed Room", "room_number": "C-0", "capacity": 4,
                                                       "is_active": False}).json()
    assert book(client, trainer, r, uniq_day(), "10:00", "11:00").status_code == 409
