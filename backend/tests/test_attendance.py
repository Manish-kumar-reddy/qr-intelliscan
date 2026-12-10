from datetime import date

import pytest
from sqlalchemy import delete

from app.database import SessionLocal
from app.models import AttendanceRecord
from app.utils import set_setting

OFFICE = (17.4435, 78.3772)
MONDAY = "2026-12-07"  # a Monday


@pytest.fixture(scope="module", autouse=True)
def office(client, admin):
    r = client.post("/api/attendance/offices", headers=admin,
                    json={"name": "Test HQ", "latitude": OFFICE[0], "longitude": OFFICE[1], "radius_m": 150})
    assert r.status_code == 201
    yield r.json()
    client.delete(f"/api/attendance/offices/{r.json()['id']}", headers=admin)


@pytest.fixture(autouse=True)
def clean_today():
    with SessionLocal() as db:
        db.execute(delete(AttendanceRecord).where(AttendanceRecord.work_date == date.fromisoformat(MONDAY)))
        set_setting(db, "geofence_policy", "reject")
        db.commit()


def my_qr(client, headers):
    return client.get("/api/employees/me", headers=headers).json()["qr_url"]


def scan(client, headers, payload, lat=OFFICE[0], lon=OFFICE[1], acc=15.0, **extra):
    return client.post("/api/attendance/scan", headers=headers,
                       json={"qr_payload": payload, "latitude": lat, "longitude": lon, "accuracy": acc, **extra})


def test_qr_url_uses_public_base_url(client, employee):
    assert my_qr(client, employee).startswith("https://intelliscan.test/e/")


def test_valid_scan_then_duplicate(client, employee, freeze):
    freeze(f"{MONDAY} 10:05")
    r = scan(client, employee, my_qr(client, employee))
    assert r.status_code == 200, r.text
    assert r.json()["window"]["key"] == "morning"
    assert r.json()["location_status"] == "verified"
    dup = scan(client, employee, my_qr(client, employee))
    assert dup.status_code == 409 and dup.json()["reason"] == "duplicate"


def test_three_scans_is_full(client, employee, freeze):
    qr = my_qr(client, employee)
    for t in ("10:10", "14:10", "17:45"):
        freeze(f"{MONDAY} {t}")
        assert scan(client, employee, qr).status_code == 200
    freeze(f"{MONDAY} 18:30")
    today = client.get("/api/attendance/me/today", headers=employee).json()
    assert today["status"] == "full" and today["completed"] == 3


def test_partial_after_day_ends(client, employee, freeze):
    freeze(f"{MONDAY} 14:05")
    assert scan(client, employee, my_qr(client, employee)).status_code == 200
    freeze(f"{MONDAY} 19:00")
    assert client.get("/api/attendance/me/today", headers=employee).json()["status"] == "partial"


def test_outside_window_rejected(client, employee, freeze):
    freeze(f"{MONDAY} 11:00")
    r = scan(client, employee, my_qr(client, employee))
    assert r.status_code == 400 and r.json()["reason"] == "outside_window"
    assert r.json()["next_window"]["key"] == "afternoon"


def test_window_end_is_exclusive(client, employee, freeze):
    freeze(f"{MONDAY} 10:30")
    assert scan(client, employee, my_qr(client, employee)).json()["reason"] == "outside_window"


def test_cannot_use_another_employees_qr(client, admin, employee, freeze):
    freeze(f"{MONDAY} 10:05")
    other = next(e for e in client.get("/api/employees", headers=admin).json() if e["username"] != "employee")
    r = scan(client, employee, other["qr_url"])
    assert r.status_code == 403 and r.json()["reason"] == "not_your_qr"


def test_geofence_reject_and_flag(client, admin, employee, freeze):
    freeze(f"{MONDAY} 10:05")
    far = scan(client, employee, my_qr(client, employee), lat=17.4535, lon=78.3772)  # ~1.1 km away
    assert far.status_code == 403 and far.json()["reason"] == "outside_geofence"
    client.put("/api/settings", headers=admin, json={"geofence_policy": "flag"})
    flagged = scan(client, employee, my_qr(client, employee), lat=17.4535, lon=78.3772)
    assert flagged.status_code == 200 and flagged.json()["location_status"] == "flagged"


def test_location_denied_and_low_accuracy(client, employee, freeze):
    freeze(f"{MONDAY} 10:05")
    r = client.post("/api/attendance/scan", headers=employee,
                    json={"qr_payload": my_qr(client, employee), "location_error": "permission_denied"})
    assert r.status_code == 422 and "denied" in r.json()["detail"]
    r = scan(client, employee, my_qr(client, employee), acc=900)
    assert r.status_code == 422 and r.json()["reason"] == "low_accuracy"


def test_weekend_rejected(client, employee, freeze):
    freeze("2026-12-06 10:05")  # Sunday
    assert scan(client, employee, my_qr(client, employee)).json()["reason"] == "non_working_day"


def test_admin_reports_and_csv(client, admin, employee, freeze):
    freeze(f"{MONDAY} 10:05")
    scan(client, employee, my_qr(client, employee))
    s = client.get(f"/api/attendance/summary?day={MONDAY}", headers=admin).json()
    assert s["total_employees"] > 0 and s["present"] >= 1
    csv = client.get(f"/api/attendance/export.csv?start={MONDAY}&end={MONDAY}", headers=admin)
    assert csv.status_code == 200 and "Employee ID" in csv.text
    assert client.get("/api/attendance/summary", headers=employee).status_code == 403
