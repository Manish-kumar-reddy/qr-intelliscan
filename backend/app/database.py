"""SQLAlchemy engine/session setup with SQLite hardening."""
from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

import anyio
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from starlette.requests import HTTPConnection

from .config import get_settings


class Base(DeclarativeBase):
    pass


POOL_WAIT_S = 10


def make_engine(url: str):
    is_sqlite = url.startswith("sqlite")
    if is_sqlite:
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 20}, pool_pre_ping=True)
    else:
        # Small pool: the Supabase free tier allows a limited number of pooler clients and the Render free
        # instance runs one worker. Session-mode pooler (port 5432) keeps server-side prepared statements valid;
        # prepare_threshold=None also makes the transaction-mode pooler (6543) safe.
        s = get_settings()
        engine = create_engine(
            url,
            pool_size=s.db_pool_size, max_overflow=s.db_max_overflow, pool_recycle=280, pool_pre_ping=True,
            pool_timeout=POOL_WAIT_S,
            connect_args={"connect_timeout": 15, "prepare_threshold": None, "application_name": "qr-intelliscan"},
        )
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=20000")
            cur.close()
    return engine


engine = make_engine(get_settings().db_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class ServerBusy(Exception):
    """Too many requests at once. Answered as 503 with Retry-After (main.py); the request did nothing yet."""


class RequestGate:
    """Limits how many requests work with the database at the same time.

    Endpoints run in 40 worker threads and share a few database connections. A request keeps its connection while it
    waits for its next thread. So once 40 others occupied every thread waiting for a connection, nobody could finish
    and the whole website stood still until the pool gave up. Requests above the limit now wait here, where waiting
    costs no thread, and one client (one sign-in) can never take all places, whatever its browser does.
    """
    TOTAL = 24            # well below the 40 worker threads, so a request that has a connection always gets a thread
    PER_CLIENT = 5        # below the size of the connection pool
    WAIT_S = 20.0

    def __init__(self):
        self._loops: WeakKeyDictionary = WeakKeyDictionary()      # a lock belongs to one event loop (tests use several)

    @asynccontextmanager
    async def place(self, client: str | None) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        total, clients = self._loops.setdefault(loop, (asyncio.Semaphore(self.TOTAL), {}))
        until = loop.time() + self.WAIT_S
        own = clients.setdefault(client, [asyncio.Semaphore(self.PER_CLIENT), 0]) if client else None
        if own:
            own[1] += 1
        held: list[asyncio.Semaphore] = []
        try:
            for sem in ([own[0]] if own else []) + [total]:
                try:
                    async with asyncio.timeout_at(until):
                        await sem.acquire()
                except TimeoutError:
                    raise ServerBusy from None
                held.append(sem)
            yield
        finally:
            for sem in reversed(held):
                sem.release()
            if own:
                own[1] -= 1
                if not own[1]:
                    clients.pop(client, None)


gate = RequestGate()


async def get_db(conn: HTTPConnection) -> AsyncIterator[Session]:
    async with gate.place(conn.headers.get("authorization")):
        db = SessionLocal()
        try:
            yield db
        finally:
            with anyio.CancelScope(shield=True):          # also when the browser hung up: the connection goes back
                await anyio.to_thread.run_sync(db.close)


# Database-level guarantees that hold even under concurrent requests.
# SQLite serialises writers, so a BEFORE INSERT/UPDATE trigger is atomic with the write.
SQLITE_TRIGGERS = [
    """
    CREATE TRIGGER IF NOT EXISTS trg_booking_no_overlap_insert
    BEFORE INSERT ON room_bookings
    WHEN NEW.status = 'confirmed'
    BEGIN
      SELECT RAISE(ABORT, 'BOOKING_OVERLAP')
      WHERE EXISTS (
        SELECT 1 FROM room_bookings b
        WHERE b.room_id = NEW.room_id AND b.status = 'confirmed'
          AND b.start_at < NEW.end_at AND b.end_at > NEW.start_at
      );
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_booking_no_overlap_update
    BEFORE UPDATE OF start_at, end_at, room_id, status ON room_bookings
    WHEN NEW.status = 'confirmed'
    BEGIN
      SELECT RAISE(ABORT, 'BOOKING_OVERLAP')
      WHERE EXISTS (
        SELECT 1 FROM room_bookings b
        WHERE b.id != NEW.id AND b.room_id = NEW.room_id AND b.status = 'confirmed'
          AND b.start_at < NEW.end_at AND b.end_at > NEW.start_at
      );
    END;
    """,
]


def create_schema() -> None:
    from . import models  # noqa: F401  (register models)
    from .intern_migration import migrate as migrate_interns

    migrate_interns(engine)          # student -> intern renames; must run before create_all (idempotent)
    Base.metadata.create_all(engine)
    if engine.url.get_backend_name() == "sqlite":
        upgrade_user_roles(engine)
        with engine.begin() as conn:
            _upgrade_sqlite(conn)
            for ddl in SQLITE_TRIGGERS:
                conn.execute(text(ddl))
    elif engine.url.get_backend_name() == "postgresql":
        fp = schema_fingerprint()
        with engine.begin() as conn:
            # Fast path for restarts and cold starts: one query, when the schema already matches this code version.
            stored = conn.execute(text("SELECT value FROM app_settings WHERE key = 'schema_fingerprint'")).scalar()
            if stored == fp or stored == f'"{fp}"':
                return
            # One instance at a time runs the upgrade (a redeploy briefly overlaps the old instance).
            conn.execute(text("SELECT pg_advisory_xact_lock(724100)"))
            _upgrade_postgres(conn)
            conn.execute(text("DELETE FROM app_settings WHERE key = 'schema_fingerprint'"))
            conn.execute(text("INSERT INTO app_settings (key, value) VALUES ('schema_fingerprint', CAST(:v AS JSON))"),
                         {"v": f'"{fp}"'})


def schema_fingerprint() -> str:
    """Changes whenever the tables, the column upgrades or the trigger change (i.e. with each schema-relevant release)."""
    import hashlib

    from sqlalchemy.schema import CreateTable

    ddl = "\n".join(str(CreateTable(t).compile(engine)) for t in Base.metadata.sorted_tables)
    raw = ddl + repr(SQLITE_COLUMN_UPGRADES) + PG_BOOKING_FUNCTION + repr(PG_INDEXES)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


# PostgreSQL equivalent of the SQLite triggers. A per-room advisory lock serialises concurrent bookings of the same
# room, so two overlapping inserts cannot both pass the check (READ COMMITTED would otherwise allow it).
PG_BOOKING_FUNCTION = """
CREATE OR REPLACE FUNCTION qris_booking_no_overlap() RETURNS trigger AS $$
BEGIN
  IF NEW.status = 'confirmed' THEN
    PERFORM pg_advisory_xact_lock(724200, NEW.room_id);
    IF EXISTS (SELECT 1 FROM room_bookings b WHERE b.id IS DISTINCT FROM NEW.id AND b.room_id = NEW.room_id
               AND b.status = 'confirmed' AND b.start_at < NEW.end_at AND b.end_at > NEW.start_at) THEN
      RAISE EXCEPTION 'BOOKING_OVERLAP' USING ERRCODE = 'exclusion_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
"""

# Foreign keys used in lookups (PostgreSQL does not index foreign keys automatically).
PG_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_submissions_option_id ON submissions(option_id)",
    "CREATE INDEX IF NOT EXISTS ix_recovery_events_incident_id ON recovery_events(incident_id)",
    "CREATE INDEX IF NOT EXISTS ix_ticket_attachments_message_id ON ticket_attachments(message_id)",
    "CREATE INDEX IF NOT EXISTS ix_form_submissions_employee_id ON form_submissions(employee_id)",
    "CREATE INDEX IF NOT EXISTS ix_form_submissions_intern_id ON form_submissions(intern_id)",
    "CREATE INDEX IF NOT EXISTS ix_form_submissions_user_id ON form_submissions(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_attendance_records_office_id ON attendance_records(office_id)",
    "CREATE INDEX IF NOT EXISTS ix_ticket_messages_author_id ON ticket_messages(author_id)",
    "CREATE INDEX IF NOT EXISTS ix_assessments_series_id ON assessments(series_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_room_bookings_ticket_token ON room_bookings(ticket_token)",
    "CREATE INDEX IF NOT EXISTS ix_room_entry_events_room_id ON room_entry_events(room_id)",
    "CREATE INDEX IF NOT EXISTS ix_room_entry_events_owner_id ON room_entry_events(owner_id)",
]

_PG_TYPES = {"DATETIME": "TIMESTAMP WITHOUT TIME ZONE", "JSON": "JSON"}


def _pg_ddl(ddl: str) -> str:
    """Translate the SQLite column DDL above to PostgreSQL."""
    head, _, rest = ddl.partition(" ")
    out = (_PG_TYPES.get(head, head) + (" " + rest if rest else ""))
    if head == "BOOLEAN":
        out = out.replace("DEFAULT 0", "DEFAULT false").replace("DEFAULT 1", "DEFAULT true")
    return out


def _upgrade_postgres(conn) -> None:
    for table, columns in SQLITE_COLUMN_UPGRADES.items():
        existing = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = :t"), {"t": table})}
        for name, ddl in columns:
            if name not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {_pg_ddl(ddl)}"))
    conn.execute(text(PG_BOOKING_FUNCTION))
    conn.execute(text("DROP TRIGGER IF EXISTS trg_booking_no_overlap ON room_bookings"))
    conn.execute(text("CREATE TRIGGER trg_booking_no_overlap BEFORE INSERT OR UPDATE OF start_at, end_at, room_id, "
                      "status ON room_bookings FOR EACH ROW EXECUTE FUNCTION qris_booking_no_overlap()"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_room_bookings_created_by ON room_bookings(created_by)"))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email_ci ON users(lower(email)) "
                      "WHERE email IS NOT NULL AND email <> ''"))
    for ddl in PG_INDEXES:
        conn.execute(text(ddl))


# Columns added after the first release. create_all() never alters existing tables, so they are added here.
# Every new column is nullable, so existing rows stay valid.
SQLITE_COLUMN_UPGRADES = {
    "users": [
        ("password_changed_at", "DATETIME"),
        ("must_change_password", "BOOLEAN NOT NULL DEFAULT 0"),
        ("temp_password_expires_at", "DATETIME"),
    ],
    "employees": [("branch", "VARCHAR(120)"), ("show_photo_public", "BOOLEAN NOT NULL DEFAULT 1"),
                  ("personal_email_public", "BOOLEAN NOT NULL DEFAULT 0"), ("blood_group", "VARCHAR(24)")],
    "company_info": [
        ("legal_name", "VARCHAR(200)"), ("mission", "TEXT"), ("vision", "TEXT"), ("careers_url", "VARCHAR(300)"),
        ("products", "JSON"), ("social_links", "JSON"), ("logo_path", "VARCHAR(255)"),
        ("logo_dark_path", "VARCHAR(255)"), ("icon_path", "VARCHAR(255)"),
        ("show_headcount_public", "BOOLEAN NOT NULL DEFAULT 0"), ("public_sections", "JSON"),
    ],
    "intern_profiles": [("photo_path", "VARCHAR(255)"), ("show_photo_public", "BOOLEAN NOT NULL DEFAULT 1"),
                        ("department", "VARCHAR(120)"), ("designation", "VARCHAR(120)"), ("joined_on", "DATE"),
                        ("end_on", "DATE"), ("blood_group", "VARCHAR(24)")],
    "form_submissions": [("photo_path", "VARCHAR(255)"), ("photo_public", "BOOLEAN NOT NULL DEFAULT 1")],
    "assessments": [("delivery", "VARCHAR(16) NOT NULL DEFAULT 'self_paced'"), ("series_id", "INTEGER"),
                    ("session_no", "INTEGER NOT NULL DEFAULT 1"), ("session_label", "VARCHAR(120)"),
                    ("audience", "JSON"), ("mode", "VARCHAR(16) NOT NULL DEFAULT 'qr'"), ("exam_settings", "JSON"),
                    ("announced_at", "DATETIME"), ("participants_frozen_at", "DATETIME"),
                    ("projector_view", "JSON")],
    "assessment_attempts": [("counters", "JSON"), ("camera_consent_at", "DATETIME"), ("camera_state", "VARCHAR(16)"),
                            ("camera_faces", "INTEGER")],
    "proctor_events": [("tallied", "BOOLEAN NOT NULL DEFAULT 0"), ("details", "JSON"), ("review", "VARCHAR(12)"),
                       ("reviewed_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
                       ("reviewed_at", "DATETIME")],
    "questions": [
        ("time_limit_s", "INTEGER NOT NULL DEFAULT 30"),
        ("opened_at", "DATETIME"),
        ("closes_at", "DATETIME"),
        ("scan_opened_at", "DATETIME"),
        ("answer_check", "VARCHAR(16)"),
    ],
    "room_bookings": [
        ("booked_by_name", "VARCHAR(120)"),
        ("booked_by_role", "VARCHAR(16)"),
        ("updated_at", "DATETIME"),
        ("cancelled_at", "DATETIME"),
        ("cancelled_by", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
        ("ticket_token", "VARCHAR(64)"),
        ("ended_early_at", "DATETIME"),
    ],
}


def _upgrade_sqlite(conn) -> None:
    """Idempotent, additive upgrades for databases created by earlier versions (existing rows are kept)."""
    import logging

    for table, columns in SQLITE_COLUMN_UPGRADES.items():
        existing = {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})"))}
        for name, ddl in columns:
            if name not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
    # Backfill the booker snapshot for bookings made before these columns existed.
    conn.execute(text("UPDATE room_bookings SET booked_by_name = (SELECT full_name FROM users WHERE users.id = "
                      "room_bookings.created_by), booked_by_role = (SELECT role FROM users WHERE users.id = "
                      "room_bookings.created_by) WHERE booked_by_role IS NULL"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_room_bookings_created_by ON room_bookings(created_by)"))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_room_bookings_ticket_token ON room_bookings(ticket_token)"))

    # Case-insensitive unique e-mail. Skipped (with a warning) if legacy data already contains duplicates;
    # the application still rejects new duplicates.
    dupes = conn.execute(text("SELECT lower(email) FROM users WHERE email IS NOT NULL AND email <> '' "
                              "GROUP BY lower(email) HAVING count(*) > 1")).fetchall()
    if dupes:
        logging.getLogger(__name__).warning("Not creating unique e-mail index; duplicate e-mails exist: %s",
                                            [d[0] for d in dupes])
    else:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email_ci ON users(lower(email)) "
                          "WHERE email IS NOT NULL AND email <> ''"))


_OLD_ROLE_CHECK = re.compile(r"CHECK\s*\(\s*role\s+IN\s*\([^)]*\)\s*\)", re.I)


def upgrade_user_roles(eng) -> bool:
    """Allow the optional tech_support role in databases created before it existed.

    SQLite cannot alter a CHECK constraint, so the users table is rebuilt with SQLite's documented procedure
    (https://sqlite.org/lang_altertable.html#otheralter): inside ONE transaction, with foreign keys off, create the
    new table, copy every row unchanged, drop the old table, rename, recreate its indexes, then verify the row count
    and foreign keys before committing. Any failure rolls back and leaves the original table untouched.
    Returns True when a rebuild happened."""
    import logging

    from .models import ROLE_CHECK

    log = logging.getLogger(__name__)
    raw = eng.raw_connection()
    try:
        cur = raw.cursor()
        row = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        if not row or "tech_support" in row[0] or not _OLD_ROLE_CHECK.search(row[0]):
            return False
        new_sql = _OLD_ROLE_CHECK.sub(f"CHECK ({ROLE_CHECK})", row[0], count=1)
        new_sql = re.sub(r'^CREATE TABLE\s+"?users"?', "CREATE TABLE users_new", new_sql, count=1, flags=re.I)
        indexes = [r[0] for r in cur.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name='users' "
                                             "AND sql IS NOT NULL")]
        before = cur.execute("SELECT count(*) FROM users").fetchone()[0]
        cur.execute("PRAGMA foreign_keys=OFF")              # must be set outside a transaction
        cur.execute("BEGIN IMMEDIATE")
        try:
            cur.execute(new_sql)
            cur.execute("INSERT INTO users_new SELECT * FROM users")
            cur.execute("DROP TABLE users")
            cur.execute("ALTER TABLE users_new RENAME TO users")
            for ddl in indexes:
                cur.execute(ddl)
            after = cur.execute("SELECT count(*) FROM users").fetchone()[0]
            problems = cur.execute("PRAGMA foreign_key_check").fetchall()
            if after != before or problems:
                raise RuntimeError(f"users rebuild check failed (rows {before}->{after}, fk problems {problems[:3]})")
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
        finally:
            cur.execute("PRAGMA foreign_keys=ON")
        log.warning("Upgraded the users table to allow the tech_support role (%s rows kept)", after)
        return True
    finally:
        raw.close()
