"""Intern module: Student -> Intern migration, intern onboarding fields, emerald ID cards, intern attendance (own
table and schedule), My ID Card, assessment results, bulk exports and backward compatibility with 'student'."""
import io
import zipfile
from datetime import date

import pytest
from PIL import Image
from sqlalchemy import create_engine, delete, func, select, text

from app.database import SessionLocal
from app.models import InternAttendanceRecord, InternProfile, User
from app.routers.interns import missing_fields
from app.services import collect as col
from app.utils import set_setting

from .conftest import login
from .test_collect import make_form, stu_values, submit, subs, tag

OFFICE = (17.4435, 78.3772)


def demo_code() -> str:
    """The demo intern's ID (the next AISINT number when the test database was seeded)."""
    with SessionLocal() as db:
        return db.scalar(select(InternProfile.intern_code).join(User, User.id == InternProfile.user_id)
                         .where(User.username == "intern"))
MONDAY = "2026-12-07"


# --------------------------------------------------------------------------- migration
def _legacy_sqlite(path):
    """A database in the pre-rename shape: student_profiles, student_id columns, role/audience 'student'."""
    from app import intern_migration as im
    from app.database import Base
    eng = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(eng)
    raw = eng.raw_connection()
    cur = raw.cursor()
    cur.execute("PRAGMA foreign_keys=OFF")
    cur.execute("BEGIN")
    cur.execute("ALTER TABLE intern_profiles RENAME TO student_profiles")
    cur.execute("ALTER TABLE student_profiles RENAME COLUMN intern_code TO student_code")
    for t in ("form_submissions", "submissions", "rescan_grants"):
        cur.execute(f"ALTER TABLE {t} RENAME COLUMN intern_id TO student_id")
    im._sqlite_rebuild(cur, "users", im._ROLE, "role IN ('admin','employee','trainer','student','tech_support')",
                       im._select_with(cur, "users", "role", "role"))
    im._sqlite_rebuild(cur, "collection_forms", im._AUD, "audience IN ('employee','student')",
                       im._select_with(cur, "collection_forms", "audience", "audience"))
    cur.execute("INSERT INTO users (id, username, full_name, role, password_hash, is_active, must_change_password, "
                "created_at) VALUES (1, 'student01', 'Old Student', 'student', 'HASH-KEEP', 1, 0, '2026-01-01')")
    cur.execute("INSERT INTO student_profiles (id, user_id, student_code, full_name, program, qr_token, "
                "show_photo_public, created_at) VALUES (1, 1, 'AISSTU1001', 'Old Student', 'BCA', 'TOKEN-KEEP', 1, "
                "'2026-01-01')")
    cur.execute("INSERT INTO collection_forms (id, audience, title, token, status, field_config, revocations, "
                "created_at, updated_at) VALUES (1, 'student', 'Old form', 'tok', 'open', '{}', 0, '2026-01-01', "
                "'2026-01-01')")
    cur.execute("INSERT INTO app_settings (key, value) VALUES ('onboarding_delivery', "
                "'{\"id_formats\": {\"student\": {\"prefix\": \"AISSTU\", \"start\": 1001}}}')")
    cur.execute("COMMIT")
    raw.close()
    return eng


def test_migration_renames_without_losing_data(tmp_path):
    from app import intern_migration as im
    eng = _legacy_sqlite(tmp_path / "legacy.db")
    assert im.migrate(eng) is True
    assert im.migrate(eng) is False                                  # idempotent
    with eng.connect() as c:
        tables = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "intern_profiles" in tables and "student_profiles" not in tables
        assert c.execute(text("SELECT role, password_hash FROM users WHERE id=1")).one() == ("intern", "HASH-KEEP")
        assert c.execute(text("SELECT intern_code, qr_token FROM intern_profiles")).one() == ("AISSTU1001", "TOKEN-KEEP")
        assert c.execute(text("SELECT audience FROM collection_forms")).scalar() == "intern"
        assert "intern_id" in {r[1] for r in c.execute(text("PRAGMA table_info(submissions)"))}
        users_sql = c.execute(text("SELECT sql FROM sqlite_master WHERE name='users'")).scalar()
        assert "'intern'" in users_sql and "'student'" not in users_sql
        v = c.execute(text("SELECT value FROM app_settings WHERE key='onboarding_delivery'")).scalar()
        assert '"intern"' in v and "AISINT" in v and '"student"' not in v
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []


def test_migration_recovers_from_an_empty_pre_created_intern_table(tmp_path):
    """A start with the new models but without the migration creates an empty intern_profiles next to the old one."""
    from app import intern_migration as im
    eng = _legacy_sqlite(tmp_path / "half.db")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE intern_profiles (id INTEGER PRIMARY KEY)"))
    assert im.migrate(eng) is True
    with eng.connect() as c:
        assert c.execute(text("SELECT intern_code FROM intern_profiles")).scalar() == "AISSTU1001"


# --------------------------------------------------------------------------- compatibility
def test_legacy_student_values_are_accepted(client, admin):
    t = tag()
    r = client.post("/api/users", headers=admin, json={"username": f"legacy{t}", "full_name": "Legacy Intern",
                                                        "role": "student", "password": "Demo12345!"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["role"] == "intern"
    f = client.post("/api/collect/forms", headers=admin, json={"audience": "student", "title": f"Old style {t}"})
    assert f.status_code == 201 and f.json()["audience"] == "intern"


def test_old_public_intern_path_still_works(client):
    with SessionLocal() as db:
        p = db.scalar(select(InternProfile).join(User, User.id == InternProfile.user_id).where(User.username == "intern"))
        token = p.qr_token
    new = client.get(f"/api/public/interns/{token}")
    old = client.get(f"/api/public/students/{token}")
    assert new.status_code == old.status_code == 200
    body = new.json()["intern"]
    assert body["intern_code"] == demo_code() and body["department"] == "Engineering"
    assert "blood_group" not in body and "phone" not in body and "roll_number" not in body


# --------------------------------------------------------------------------- onboarding
def test_intern_form_fields_and_approval(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    bad = submit(client, f, stu_values(t, joining_date="2027-06-01", end_date="2027-05-31"))
    assert bad.status_code == 422 and "end date" in bad.text.lower()
    assert submit(client, f, stu_values(t, blood_group="O+")).status_code == 201
    s = subs(client, admin, f)[0]
    out = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    res = out["results"][0]
    assert res["status"] == "approved" and res["role"] == "intern"
    assert res["code"].startswith("AISINT") and res["username"] == res["code"].lower()
    with SessionLocal() as db:
        p = db.scalar(select(InternProfile).where(InternProfile.intern_code == res["code"]))
        assert (p.department, p.designation) == ("Engineering", "Software Engineering Intern")
        assert (p.joined_on, p.end_on, p.blood_group) == (date(2026, 12, 1), date(2027, 5, 31), "O+")
        assert p.institution == "City College" and p.roll_number == f"CS-{t}".upper()
    # Emerald ID cards for the approved interns of the form.
    z = client.get(f"/api/collect/forms/{f['id']}/exports/id-cards.zip", headers=admin)
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.startswith(f"id-cards/{res['code']}") for n in names) and "id-cards-print-A4.pdf" in names


def test_intern_card_is_emerald_and_employee_card_is_navy():
    from types import SimpleNamespace as N
    from app.services.id_cards import card_image
    base = dict(full_name="Dummy Person", designation="Role", department="Dept", photo_path=None, qr_token="x")
    intern = card_image(N(employee_code="AISINT1", joined_on=date(2026, 12, 1), end_on=date(2027, 5, 31), **base),
                        "Co", "https://x.test/s/x", theme="emerald")
    emp = card_image(N(employee_code="AISEMP1", joined_on=None, **base), "Co", "https://x.test/e/x")
    assert intern.getpixel((10, 10)) == (6, 78, 59)          # #064E3B emerald header
    assert emp.getpixel((10, 10)) == (11, 21, 48)            # #0B1530 navy header


# --------------------------------------------------------------------------- my ID card
def test_my_intern_id_card(client, intern, employee):
    me = client.get("/api/interns/me", headers=intern)
    assert me.status_code == 200 and me.json()["intern_code"] == demo_code()
    assert me.json()["qr_url"].startswith("https://intelliscan.test/s/")
    pdf = client.get("/api/interns/me/id-card.pdf", headers=intern)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    png = client.get("/api/interns/me/id-card.png", headers=intern)
    assert Image.open(io.BytesIO(png.content)).getpixel((10, 10)) == (6, 78, 59)
    assert client.get("/api/interns/me", headers=employee).status_code == 404


def test_admin_intern_list_and_bulk_exports(client, admin, trainer):
    rows = client.get("/api/interns", headers=admin).json()
    demo = next(r for r in rows if r["intern_code"] == demo_code())
    assert "email_delivery" in demo and demo["is_active"]
    assert client.get("/api/interns", headers=trainer).status_code == 403
    z = client.get(f"/api/interns/exports/id-cards.zip?ids={demo['id']}", headers=admin)
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert names == [f"id-cards/{demo_code()}_Demo-Intern.png", "id-cards-print-A4.pdf"]
    q = client.get(f"/api/interns/exports/qr.zip?ids={demo['id']}", headers=admin)
    assert zipfile.ZipFile(io.BytesIO(q.content)).namelist() == [f"qr/{demo_code()}_Demo-Intern.png"]
    assert client.get("/api/interns/exports/qr.zip?ids=999999", headers=admin).status_code == 404


# --------------------------------------------------------------------------- attendance
@pytest.fixture(scope="module")
def office(client):
    a = login(client, "admin")
    r = client.post("/api/attendance/offices", headers=a,
                    json={"name": "Intern HQ", "latitude": OFFICE[0], "longitude": OFFICE[1], "radius_m": 150})
    assert r.status_code == 201
    yield r.json()
    client.delete(f"/api/attendance/offices/{r.json()['id']}", headers=a)


@pytest.fixture(autouse=False)
def clean(office):
    with SessionLocal() as db:
        db.execute(delete(InternAttendanceRecord))
        set_setting(db, "geofence_policy", "reject")
        set_setting(db, "intern_attendance", {"mode": "office", "trainers_can_manage": True})
        db.commit()
    yield


def my_qr(client, h):
    return client.get("/api/interns/me", headers=h).json()["qr_url"]


def scan(client, h, payload, lat=OFFICE[0], lon=OFFICE[1]):
    return client.post("/api/intern-attendance/scan", headers=h,
                       json={"qr_payload": payload, "latitude": lat, "longitude": lon, "accuracy": 15})


def test_intern_scan_duplicate_and_foreign_qr(client, intern, employee, freeze, clean):
    freeze(f"{MONDAY} 10:05")
    r = scan(client, intern, my_qr(client, intern))
    assert r.status_code == 200, r.text
    assert r.json()["window"]["key"] == "morning" and r.json()["location_status"] == "verified"
    assert scan(client, intern, my_qr(client, intern)).json()["reason"] == "duplicate"
    emp_qr = client.get("/api/employees/me", headers=employee).json()["qr_url"]
    assert scan(client, intern, emp_qr).json()["reason"] == "invalid_qr"
    # Employees cannot use the intern endpoint, and intern scans never touch employee attendance.
    assert scan(client, employee, emp_qr).status_code == 403
    far = scan(client, intern, my_qr(client, intern), lat=OFFICE[0] + 0.05)
    assert far.status_code in (403, 409)


def test_intern_outside_window_and_weekend(client, intern, freeze, clean):
    freeze(f"{MONDAY} 11:00")
    assert scan(client, intern, my_qr(client, intern)).json()["reason"] == "outside_window"
    freeze("2026-12-06 10:05")                                      # Sunday
    assert scan(client, intern, my_qr(client, intern)).json()["reason"] == "non_working_day"


def test_custom_internship_schedule(client, admin, intern, trainer, freeze, clean):
    sched = {"mode": "custom", "windows": [{"key": "morning", "label": "Morning", "start": "09:00", "end": "09:30"},
                                           {"key": "evening", "label": "Evening", "start": "16:00", "end": "16:30"}],
             "working_days": [0, 1, 2, 3, 4, 5], "day_end": "17:00"}
    assert client.put("/api/intern-attendance/schedule", json=sched, headers=trainer).status_code == 403
    r = client.put("/api/intern-attendance/schedule", json=sched, headers=admin)
    assert r.status_code == 200 and r.json()["effective"]["mode"] == "custom"
    bad = client.put("/api/intern-attendance/schedule", headers=admin,
                     json={**sched, "windows": [{"key": "a_a", "label": "A", "start": "10:00", "end": "09:00"}]})
    assert bad.status_code == 422
    freeze(f"{MONDAY} 10:05")                       # an office window, but not an internship one
    assert scan(client, intern, my_qr(client, intern)).json()["reason"] == "outside_window"
    freeze(f"{MONDAY} 09:10")
    assert scan(client, intern, my_qr(client, intern)).status_code == 200
    freeze(f"{MONDAY} 17:30")
    today = client.get("/api/intern-attendance/me/today", headers=intern).json()
    assert today["required"] == 2 and today["completed"] == 1 and today["status"] == "partial"
    assert [c["state"] for c in today["checkpoints"]] == ["completed", "missed"]
    summ = client.get("/api/intern-attendance/summary", params={"day": MONDAY}, headers=trainer).json()
    row = next(x for x in summ["rows"] if x["intern_code"] == demo_code())
    assert row["missed"] == ["Evening"] and row["status"] == "partial"
    month = client.get("/api/intern-attendance/me/month", params={"month": "2026-12"}, headers=intern).json()
    day = next(d for d in month["days"] if d["date"] == MONDAY)
    assert day["status"] == "partial" and month["summary"]["missed_checkpoints"] >= 1


def test_trainer_access_can_be_switched_off(client, admin, trainer, intern, clean):
    assert client.get("/api/intern-attendance/summary", headers=trainer).status_code == 200
    assert client.get("/api/intern-attendance/summary", headers=intern).status_code == 403
    client.put("/api/intern-attendance/schedule", json={"mode": "office", "trainers_can_manage": False}, headers=admin)
    assert client.get("/api/intern-attendance/summary", headers=trainer).status_code == 403
    assert client.get("/api/intern-attendance/summary", headers=admin).status_code == 200


def test_reports_and_csv(client, admin, intern, freeze, clean):
    freeze(f"{MONDAY} 10:05")
    scan(client, intern, my_qr(client, intern))
    freeze(f"{MONDAY} 19:00")
    rep = client.get("/api/intern-attendance/report", params={"start": MONDAY, "end": MONDAY}, headers=admin).json()
    row = next(x for x in rep["rows"] if x["intern_code"] == demo_code())
    assert (row["checkpoints"], row["expected_checkpoints"], row["missed_checkpoints"]) == (1, 3, 2)
    assert row["percentage"] == 33.3
    csv_ = client.get("/api/intern-attendance/export.csv", params={"start": MONDAY, "end": MONDAY}, headers=admin)
    assert csv_.status_code == 200 and demo_code() in csv_.text and "Afternoon; Evening" in csv_.text
    hist = client.get("/api/intern-attendance/me/history", headers=intern).json()
    assert hist and "intern_id" in hist[0]
    month = client.get(f"/api/intern-attendance/interns/{row['intern_id']}/month", params={"month": "2026-12"},
                       headers=admin).json()
    assert month["intern_code"] == demo_code()


def test_days_outside_the_internship_are_not_counted(client, admin, intern, freeze, clean):
    with SessionLocal() as db:
        p = db.scalar(select(InternProfile).where(InternProfile.intern_code == demo_code()))
        old = p.end_on
        p.end_on = date(2026, 12, 4)
        db.commit()
    try:
        freeze(f"{MONDAY} 10:05")
        assert scan(client, intern, my_qr(client, intern)).json()["reason"] == "internship_ended"
        summ = client.get("/api/intern-attendance/summary", params={"day": MONDAY}, headers=admin).json()
        assert all(r["intern_code"] != demo_code() for r in summ["rows"])
    finally:
        with SessionLocal() as db:
            db.get(InternProfile, p.id).end_on = old
            db.commit()


def test_employee_attendance_is_unchanged_by_intern_schedule(client, admin, clean):
    client.put("/api/intern-attendance/schedule", headers=admin, json={
        "mode": "custom", "windows": [{"key": "only", "label": "Only", "start": "08:00", "end": "08:30"}],
        "working_days": [5], "day_end": "09:00"})
    s = client.get("/api/settings", headers=admin).json()
    assert [w["key"] for w in s["attendance_windows"]] == ["morning", "afternoon", "evening"]
    assert s["working_days"] == [0, 1, 2, 3, 4]


# --------------------------------------------------------------------------- results
def test_my_results_lists_only_released_scores(client, intern, trainer):
    r = client.get("/api/assessments/my-results", headers=intern)
    assert r.status_code == 200
    for row in r.json():
        if row["results_released"]:
            assert row["score"] is not None and 0 <= row["percentage"] <= 100
        else:
            assert row["score"] is None and row["percentage"] is None
    assert client.get("/api/assessments/my-results", headers=trainer).status_code == 403


# --------------------------------------------------------------------------- scanner label lookup
def test_resolve_labels_for_lens_scanner(client, intern, admin):
    """The Lens scanner's pills: an answer code gives its letter (never correctness); an intern code says whether
    it is the scanner's own card (so the attendance scanner can show 'Mark Attendance')."""
    from app.models import AnswerOption
    with SessionLocal() as db:
        o = db.scalar(select(AnswerOption).limit(1))
        me = db.scalar(select(InternProfile).join(User).where(User.username == "intern"))
        other = db.scalar(select(InternProfile).where(InternProfile.id != me.id)) if me else None
        tok, letter, pos = o.qr_token, o.letter, o.question.position + 1
        my_tok = me.qr_token if me else None
        other_tok = other.qr_token if other else None
    r = client.post("/api/qr/resolve", json={"payload": f"https://x.test/a/{tok}"}, headers=intern).json()
    assert r["type"] == "answer" and r["letter"] == letter and r["question"] == pos
    assert not {"is_correct", "correct", "correct_option"} & set(r)
    if my_tok:
        mine = client.post("/api/qr/resolve", json={"payload": f"https://x.test/s/{my_tok}"}, headers=intern).json()
        assert mine["type"] == "intern" and mine["is_own"] is True
    if other_tok:
        theirs = client.post("/api/qr/resolve", json={"payload": f"https://x.test/s/{other_tok}"}, headers=intern).json()
        assert theirs["is_own"] is False
    txt = client.post("/api/qr/resolve", json={"payload": "hello world"}, headers=intern).json()
    assert txt["type"] == "text" and txt["path"] is None


# --------------------------------------------------------------------------- demo account upgrade, legacy linking
def test_legacy_demo_student_is_renamed_in_place(tmp_path):
    """A database seeded before the rename: 'student' / Demo Student becomes 'intern' / Demo Intern (same row, same
    password hash) and gets a complete AISINT demo record; a second run changes nothing."""
    from sqlalchemy.orm import Session as S
    from app.database import Base
    from app.seed import upgrade_demo_intern
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    Base.metadata.create_all(eng)
    with S(eng) as db:
        db.add_all([User(username="student", full_name="Demo Student", role="intern", password_hash="h1"),
                    User(username="student01", full_name="Rahul Kumar", role="intern", password_hash="h2")])
        db.commit()
        assert upgrade_demo_intern(db) is True
        db.commit()
        u = db.scalar(select(User).where(User.username == "intern"))
        assert u.full_name == "Demo Intern" and u.password_hash == "h1" and u.id == 1
        assert db.scalar(select(func.count()).select_from(User).where(User.username == "student")) == 0
        p = db.scalar(select(InternProfile).where(InternProfile.user_id == u.id))
        assert p.intern_code.startswith("AISINT") and p.institution.startswith("Demo data") and not missing_fields(p)
        assert db.scalar(select(InternProfile).where(InternProfile.user_id == 2)) is None   # legacy: untouched
        assert db.scalar(select(User.username).where(User.id == 2)) == "student01"
        assert upgrade_demo_intern(db) is False


def test_no_duplicate_intern_when_both_names_exist(tmp_path):
    from sqlalchemy.orm import Session as S
    from app.database import Base
    from app.seed import upgrade_demo_intern
    eng = create_engine(f"sqlite:///{tmp_path / 'both.db'}")
    Base.metadata.create_all(eng)
    with S(eng) as db:
        db.add_all([User(username="intern", full_name="Demo Intern", role="intern", password_hash="a"),
                    User(username="student", full_name="Demo Student", role="intern", password_hash="b")])
        db.commit()
        upgrade_demo_intern(db)
        db.commit()
        assert sorted(db.scalars(select(User.username))) == ["intern", "student"]     # nothing renamed
        assert db.scalar(select(func.count()).select_from(InternProfile)) == 1


def test_login_alias_student_signs_in_as_demo_intern(client):
    r = client.post("/api/auth/login", json={"username": "student", "password": "Demo12345"})
    assert r.status_code == 200 and r.json()["user"]["username"] == "intern"
    assert client.post("/api/auth/login", json={"username": "student", "password": "wrong"}).status_code == 401


def test_link_legacy_intern_account(client, admin, intern):
    from app.models import Submission
    t = tag()
    with SessionLocal() as db:
        u = User(username=f"legacy{t}", full_name="Legacy Person", role="intern",
                 password_hash=db.scalar(select(User.password_hash).where(User.username == "intern")))
        db.add(u)
        db.commit()
        uid, h = u.id, u.password_hash
    me = login(client, f"legacy{t}")
    assert client.get("/api/interns/me", headers=me).status_code == 404
    att = client.get("/api/intern-attendance/me/today", headers=me)
    assert att.status_code == 404 and "Interns page" in att.json()["detail"]
    un = client.get("/api/interns/unlinked", headers=admin).json()
    assert any(x["user_id"] == uid and x["username"] == f"legacy{t}" for x in un)
    assert client.get("/api/interns/unlinked", headers=intern).status_code == 403
    # Link with only what is known: the name. Nothing else is invented.
    r = client.post("/api/interns/link", json={"user_id": uid}, headers=admin)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["intern_code"].startswith("AISINT") and p["username"] == f"legacy{t}"
    assert p["department"] is None and p["joined_on"] is None and p["institution"] is None
    assert set(p["missing"]) == {"Department", "Designation", "Date of joining", "Internship end date"}
    assert client.post("/api/interns/link", json={"user_id": uid}, headers=admin).status_code == 409
    assert not any(x["user_id"] == uid for x in client.get("/api/interns/unlinked", headers=admin).json())
    # Profile and attendance work now; the ID card waits for the missing details.
    assert client.get("/api/interns/me", headers=me).json()["missing"]
    assert client.get("/api/intern-attendance/me/today", headers=me).status_code == 200
    card = client.get("/api/interns/me/id-card.pdf", headers=me)
    assert card.status_code == 409 and "Department" in card.json()["detail"] and card.json()["missing"]
    bad = client.patch(f"/api/interns/{p['id']}", headers=admin,
                       json={"joined_on": "2026-12-01", "end_on": "2026-11-01"})
    assert bad.status_code == 422
    ok = client.patch(f"/api/interns/{p['id']}", headers=admin, json={
        "department": "Engineering", "designation": "Intern", "joined_on": "2026-12-01", "end_on": "2027-05-31"})
    assert ok.status_code == 200 and ok.json()["missing"] == []
    assert client.get("/api/interns/me/id-card.pdf", headers=me).content[:4] == b"%PDF"
    assert client.patch(f"/api/interns/{p['id']}", headers=intern, json={"department": "X"}).status_code == 403
    with SessionLocal() as db:
        u = db.get(User, uid)
        assert u.username == f"legacy{t}" and u.password_hash == h
        assert db.scalar(select(func.count()).select_from(InternProfile).where(InternProfile.user_id == uid)) == 1
    # Employees are not interns.
    emp = db_user_id("employee")
    assert client.post("/api/interns/link", json={"user_id": emp}, headers=admin).status_code == 404


def db_user_id(username):
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.username == username))


def test_add_intern_creates_account_without_sending_mail(client, admin, intern):
    import os
    from pathlib import Path
    box = Path(os.environ["MAIL_OUTBOX_DIR"])
    before = len(list(box.glob("*"))) if box.exists() else 0
    t = tag()
    body = {"full_name": f"New Intern {t}", "email": f"new{t}@intern.test", "department": "AI & Data",
            "designation": "ML Intern", "joined_on": "2026-12-01", "end_on": "2027-05-31", "institution": "Test College"}
    r = client.post("/api/interns", json=body, headers=admin)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["intern_code"].startswith("AISINT") and p["missing"] == [] and p["username"]
    assert p["credential_method"] in ("activation", "temporary_password")
    assert (box.exists() and len(list(box.glob("*")))) == before or not box.exists()
    assert client.post("/api/interns", json=body, headers=admin).status_code == 409          # same e-mail
    assert client.post("/api/interns", json={**body, "email": f"x{t}@intern.test", "end_on": "2026-01-01"},
                       headers=admin).status_code == 422
    assert client.post("/api/interns", json=body, headers=intern).status_code == 403
    assert client.get(f"/api/public/interns/{p['qr_token']}").status_code == 200


def test_add_intern_activation_link_by_default(client, admin):
    """Add intern defaults to an activation link (no password anywhere); a temporary password only on request."""
    from app.services import activation
    t = tag()
    base = {"full_name": f"Link Intern {t}", "department": "AI & Data", "designation": "Intern",
            "joined_on": "2026-12-01", "end_on": "2027-05-31"}
    r = client.post("/api/interns", json={**base, "email": f"link{t}@intern.test"}, headers=admin).json()
    assert r["credential_method"] == "activation" and "temp_password" not in r
    with SessionLocal() as db:
        u = db.get(User, r["user_id"])
        assert activation.is_pending(u) and not u.must_change_password
    link = client.post(f"/api/onboarding/accounts/{r['user_id']}/activation-link", headers=admin)
    assert link.status_code in (200, 201) and "/activate" in str(link.json())
    tp = client.post("/api/interns", json={**base, "full_name": f"Temp Intern {t}", "email": f"temp{t}@intern.test",
                                           "credential_method": "temporary_password"}, headers=admin).json()
    assert tp["credential_method"] == "temporary_password" and len(tp["temp_password"]) >= 12
    assert client.post("/api/auth/login", json={"username": tp["username"], "password": tp["temp_password"]}).status_code == 200
