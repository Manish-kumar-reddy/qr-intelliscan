import hashlib

from app.security import hash_password, needs_rehash, verify_password
from app.utils import extract_token, qr_kind


def test_login_and_me(client, admin):
    r = client.get("/api/auth/me", headers=admin)
    assert r.status_code == 200
    assert r.json()["role"] == "admin"


def test_bad_password_rejected(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong-pass1"})
    assert r.status_code == 401
    assert "Invalid" in r.json()["detail"]


def test_missing_token_is_401(client):
    assert client.get("/api/employees").status_code == 401
    assert client.get("/api/employees", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_backend_role_enforcement(client, student, employee, trainer):
    assert client.get("/api/employees", headers=student).status_code == 403
    assert client.get("/api/employees", headers=trainer).status_code == 403
    assert client.post("/api/rooms/bookings", headers=employee, json={
        "room_id": 1, "purpose": "x", "start_at": "2030-01-01T10:00", "end_at": "2030-01-01T11:00"}).status_code == 403
    assert client.post("/api/assessments", headers=employee, json={"title": "Nope"}).status_code == 403
    assert client.get("/api/dashboard/admin", headers=trainer).status_code == 403
    assert client.put("/api/company", headers=employee, json={"name": "Hack"}).status_code == 403
    assert client.get("/api/activity", headers=student).status_code == 403


def test_bcrypt_and_legacy_pbkdf2():
    h = hash_password("Secret123")
    assert h.startswith("$2") and verify_password("Secret123", h) and not verify_password("nope", h)
    salt = "abc"
    legacy = "pbkdf2_sha256$200000$abc$" + hashlib.pbkdf2_hmac("sha256", b"Demo12345", salt.encode(), 200000).hex()
    assert verify_password("Demo12345", legacy)
    assert needs_rehash(legacy) and not needs_rehash(h)


def test_weak_password_rejected(client, admin):
    r = client.post("/api/users", headers=admin, json={"username": "weakling", "full_name": "Weak User",
                                                         "role": "student", "password": "abcdefgh"})
    assert r.status_code == 422


def test_qr_payload_parsing():
    assert extract_token("https://x.com/e/AbC123") == "AbC123"
    assert extract_token("http://10.0.0.5:5173/?profile=Legacy99") == "Legacy99"
    assert extract_token("  rawToken/ ") == "rawToken"
    assert qr_kind("https://x.com/r/tok") == "r"
    assert qr_kind("http://h/?room=abc") == "r"
