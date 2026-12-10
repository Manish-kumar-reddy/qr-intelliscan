"""Creating a login for an existing employee that shows "No account" — without touching the employee record."""
from datetime import date, datetime

import pytest

from .conftest import login


def _employee_without_login(client, admin, name, code, email=None, active=True):
    r = client.post("/api/employees", headers=admin, json={
        "full_name": name, "designation": "Analyst", "department": "Finance", "employee_code": code,
        "work_email": email})
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["username"] is None and e["user_id"] is None
    if not active:
        e = client.post(f"/api/employees/{e['id']}/status", headers=admin, params={"active": False}).json()
    return e


def _add_history(employee_id: int, days: int = 3) -> int:
    """Give the employee attendance history that predates the login account."""
    from app.database import SessionLocal
    from app.models import AttendanceRecord
    with SessionLocal() as db:
        for d in range(days):
            day = date(2026, 11, 2 + d)
            db.add(AttendanceRecord(employee_id=employee_id, work_date=day, window="morning",
                                    scanned_at=datetime(2026, 11, 2 + d, 4, 40), location_status="verified",
                                    note="history before login"))
        db.commit()
    return days


def _employee_count(client, admin):
    return len(client.get("/api/employees", headers=admin, params={"status": "all"}).json())


def test_employees_menu_workflow_links_login_in_place(client, admin):
    e = _employee_without_login(client, admin, "Meera Joshi", "EMP-7001", "Meera.Joshi@example.com")
    history = _add_history(e["id"])
    before_count = _employee_count(client, admin)

    r = client.post(f"/api/employees/{e['id']}/account", headers=admin,
                    json={"username": "meera.joshi", "password": "Ledger-2031x"})
    assert r.status_code == 201, r.text
    linked = r.json()
    # Same record: same id, employee ID and QR token; the account is now shown instead of "No account".
    assert linked["id"] == e["id"] and linked["employee_code"] == "EMP-7001"
    assert linked["qr_token"] == e["qr_token"] and linked["qr_url"] == e["qr_url"]
    assert linked["username"] == "meera.joshi" and linked["user_id"]
    assert _employee_count(client, admin) == before_count  # no duplicate employee

    # The employee signs in and sees their existing ID and full attendance history.
    h = login(client, "meera.joshi", "Ledger-2031x")
    me = client.get("/api/employees/me", headers=h).json()
    assert me["id"] == e["id"] and me["employee_code"] == "EMP-7001" and me["qr_token"] == e["qr_token"]
    hist = client.get("/api/attendance/me/history", headers=h).json()
    items = hist["items"] if isinstance(hist, dict) else hist
    assert len([x for x in items if x.get("note") == "history before login" or x.get("window") == "morning"]) >= history

    # The account defaults to the work e-mail (normalised), is an employee account and is in Settings → Users.
    users = {u["username"]: u for u in client.get("/api/users", headers=admin).json()}
    assert users["meera.joshi"]["role"] == "employee" and users["meera.joshi"]["email"] == "meera.joshi@example.com"
    assert users["meera.joshi"]["employee"]["employee_code"] == "EMP-7001"

    # The public QR profile still resolves to the same person.
    assert client.get(f"/api/public/employees/{e['qr_token']}").json()["employee"]["employee_code"] == "EMP-7001"

    # Audit trail.
    acts = client.get("/api/activity", headers=admin, params={"action": "employee.account_created"}).json()
    assert any("meera.joshi" in a["summary"] and "EMP-7001" in a["summary"] for a in acts)


def test_cannot_link_twice_or_reuse_credentials(client, admin):
    e = _employee_without_login(client, admin, "Kiran Rao", "EMP-7002")
    assert client.post(f"/api/employees/{e['id']}/account", headers=admin,
                       json={"username": "kiran.rao", "password": "Kiran-acct-7"}).status_code == 201
    again = client.post(f"/api/employees/{e['id']}/account", headers=admin,
                        json={"username": "kiran.rao2", "password": "Kiran-acct-8"})
    assert again.status_code == 409 and again.json()["reason"] == "already_linked"

    other = _employee_without_login(client, admin, "Kiran Other", "EMP-7003", "kiran.other@example.com")
    dup_user = client.post(f"/api/employees/{other['id']}/account", headers=admin,
                           json={"username": "KIRAN.RAO", "password": "Another-pass-1"})
    assert dup_user.status_code == 409 and dup_user.json()["field"] == "username"
    dup_mail = client.post(f"/api/employees/{other['id']}/account", headers=admin,
                           json={"username": "kiran.other", "password": "Another-pass-1", "email": "MEERA.JOSHI@example.com"})
    assert dup_mail.status_code == 409 and dup_mail.json()["field"] == "email"
    weak = client.post(f"/api/employees/{other['id']}/account", headers=admin,
                       json={"username": "kiran.other", "password": "kiran.other1"})
    assert weak.status_code == 422
    # A failed attempt leaves the employee untouched and still without a login.
    still = client.get(f"/api/employees/{other['id']}", headers=admin).json()
    assert still["username"] is None and still["qr_token"] == other["qr_token"]


def test_only_admin_can_create_employee_logins(client, trainer, employee, student, admin):
    e = _employee_without_login(client, admin, "Guarded Person", "EMP-7004")
    for h in (trainer, employee, student, {}):
        r = client.post(f"/api/employees/{e['id']}/account", headers=h, json={"username": "guarded", "password": "Guarded-pass1"})
        assert r.status_code in (401, 403)
    assert client.post("/api/employees/999999/account", headers=admin,
                       json={"username": "ghost.user", "password": "Ghost-pass-1"}).status_code == 404


def test_inactive_employee_gets_disabled_login(client, admin):
    e = _employee_without_login(client, admin, "Dormant Person", "EMP-7005", active=False)
    r = client.post(f"/api/employees/{e['id']}/account", headers=admin, json={"username": "dormant", "password": "Sleepy-acct-42"})
    assert r.status_code == 201
    assert client.post("/api/auth/login", json={"username": "dormant", "password": "Sleepy-acct-42"}).status_code == 403
    client.post(f"/api/employees/{e['id']}/status", headers=admin, params={"active": True})
    login(client, "dormant", "Sleepy-acct-42")


def test_settings_users_can_link_existing_employee(client, admin):
    e = _employee_without_login(client, admin, "Farah Khan", "EMP-7006", "farah.khan@example.com")
    before = _employee_count(client, admin)
    r = client.post("/api/users", headers=admin, json={
        "username": "farah.k", "full_name": "Farah Khan", "role": "employee", "password": "Settings-link-1",
        "employee_id": e["id"]})
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["employee"]["id"] == e["id"] and u["employee"]["employee_code"] == "EMP-7006"
    assert u["employee"]["qr_token"] == e["qr_token"] and u["email"] == "farah.khan@example.com"
    assert _employee_count(client, admin) == before
    login(client, "farah.k", "Settings-link-1")
    # Linking requires the employee role and an unlinked employee.
    bad = client.post("/api/users", headers=admin, json={"username": "farah.t", "full_name": "Farah T", "role": "trainer",
                                                         "password": "Settings-link-2", "employee_id": e["id"]})
    assert bad.status_code == 422
    twice = client.post("/api/users", headers=admin, json={"username": "farah.two", "full_name": "Farah Khan",
                                                           "role": "employee", "password": "Settings-link-3", "employee_id": e["id"]})
    assert twice.status_code == 409 and twice.json()["reason"] == "already_linked"


def test_settings_users_new_employee_still_creates_record(client, admin):
    before = _employee_count(client, admin)
    u = client.post("/api/users", headers=admin, json={"username": "fresh.hire", "full_name": "Fresh Hire", "role": "employee",
                                                       "password": "New-hire-2031", "department": "Sales"}).json()
    assert u["employee"]["employee_code"].startswith("AISEMP") and _employee_count(client, admin) == before + 1
