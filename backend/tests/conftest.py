import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="qris-test-"))
os.environ.update({
    "APP_ENV": "test",
    "DATABASE_URL": f"sqlite:///{_tmp / 'test.db'}",
    "LEGACY_DB_PATH": str(_tmp / "no-legacy.db"),
    "UPLOAD_DIR": str(_tmp / "uploads"),
    "PRIVATE_UPLOAD_DIR": str(_tmp / "private_uploads"),
    "MONITOR_DIR": str(_tmp / "monitor"),
    "LOG_DIR": str(_tmp / "logs"),
    "SEED_DEMO_DATA": "true",
    "JWT_SECRET": "test-secret-key-that-is-long-enough-1234567890",
    "AI_PROVIDER": "none",
    "AI_API_KEY": "",
    "GEMINI_API_KEY": "",          # tests never call a real cloud API
    "GEMINI_MODEL": "",
    "GEMINI_FALLBACK_MODELS": "",
    "AI_FALLBACK_PROVIDER": "none",
    "AI_PRIVATE_PROVIDER": "none",
    "GOOGLE_SERVICE_ACCOUNT_FILE": "",
    "SUPABASE_URL": "",               # permanent file store off; test_storage.py uses a fake one
    "SUPABASE_SERVICE_ROLE_KEY": "",
    "PUBLIC_APP_URL": "https://intelliscan.test",
    "DEMO_PASSWORD": "Demo12345",
    # E-mail never leaves the machine in tests: messages are written to a temporary outbox.
    "MAIL_PROVIDER": "outbox",
    "MAIL_OUTBOX_DIR": str(_tmp / "outbox"),
    "MAIL_FROM": "onboarding@intelliscan.test",
    "MAIL_ALLOWED_RECIPIENTS": "",
    "GMAIL_CLIENT_ID": "", "GMAIL_CLIENT_SECRET": "", "GMAIL_REFRESH_TOKEN": "",
    "SMTP_HOST": "", "SMTP_PASSWORD": "",
})
if os.environ.get("TEST_DATABASE_URL"):
    # Run the same suite against PostgreSQL (e.g. a throwaway local server). The schema is wiped first.
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    import sqlalchemy as _sa
    _u = os.environ["DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1)
    with _sa.create_engine(_u).begin() as _c:
        _c.execute(_sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

CLOCK_MODULES = ["app.utils", "app.routers.attendance", "app.routers.intern_attendance", "app.routers.assessments", "app.routers.rooms",
                 "app.services.rooms", "app.routers.misc", "app.routers.company", "app.routers.sessions",
                 "app.services.assessment_sessions", "app.services.activation", "app.services.delivery",
                 "app.services.room_tickets", "app.routers.room_entry", "app.routers.exam", "app.services.attempts",
                 "app.routers.projector"]


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def login(client, username, password="Demo12345"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin(client):
    return login(client, "admin")


@pytest.fixture(scope="session")
def employee(client):
    return login(client, "employee")


@pytest.fixture(scope="session")
def trainer(client):
    return login(client, "trainer")


@pytest.fixture(scope="session")
def intern(client):
    return login(client, "intern")


@pytest.fixture
def freeze(monkeypatch):
    """freeze('2026-12-07 10:05') sets the server clock (IST input) for all modules."""
    import importlib
    from zoneinfo import ZoneInfo

    def _set(local: str):
        dt = datetime.fromisoformat(local).replace(tzinfo=ZoneInfo("Asia/Kolkata"))
        utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
        for name in CLOCK_MODULES:
            mod = importlib.import_module(name)
            if hasattr(mod, "now_utc"):
                monkeypatch.setattr(mod, "now_utc", lambda utc=utc: utc)
        return utc
    return _set
