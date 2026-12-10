"""One-time, idempotent migration from the old "student" terminology to "intern".

Runs before create_all() (otherwise create_all would create an empty intern_profiles table next to the old one).
Nothing is deleted or regenerated: tables and columns are RENAMED (data, primary keys, QR tokens, passwords and
foreign keys stay exactly as they are) and role / audience values are UPDATED in place.

  student_profiles                -> intern_profiles      (student_code -> intern_code)
  form_submissions.student_id     -> intern_id
  submissions.student_id          -> intern_id            (assessment answers)
  rescan_grants.student_id        -> intern_id            (origin 'student' -> 'intern')
  users.role 'student'            -> 'intern'             (CHECK constraint updated)
  collection_forms.audience       -> 'intern'             (CHECK constraint updated)
  assessments.audience mode 'students' -> 'interns'; room_bookings.booked_by_role; onboarding settings key

PostgreSQL: one transaction (DDL is transactional). SQLite: RENAME TABLE/COLUMN (3.25+) plus the documented table
rebuild for CHECK constraints, in one transaction with foreign keys off, verified by row counts and
PRAGMA foreign_key_check before COMMIT. Any failure rolls back and leaves the database unchanged.
"""
from __future__ import annotations

import json
import logging
import re

from sqlalchemy import text

log = logging.getLogger(__name__)

COLUMN_RENAMES = [("intern_profiles", "student_code", "intern_code"), ("form_submissions", "student_id", "intern_id"),
                  ("submissions", "student_id", "intern_id"), ("rescan_grants", "student_id", "intern_id")]
INDEX_RENAMES = [("student_profiles_pkey", "intern_profiles_pkey"),
                 ("student_profiles_user_id_key", "intern_profiles_user_id_key"),
                 ("ix_student_profiles_roll_number", "ix_intern_profiles_roll_number"),
                 ("ix_student_profiles_qr_token", "ix_intern_profiles_qr_token"),
                 ("ix_student_profiles_student_code", "ix_intern_profiles_intern_code"),
                 ("ix_submissions_student_id", "ix_submissions_intern_id"),
                 ("ix_form_submissions_student_id", "ix_form_submissions_intern_id"),
                 ("ix_rescan_grants_student_id", "ix_rescan_grants_intern_id")]


def _data_updates(conn) -> None:
    """Value changes that are the same on both databases (constraints already allow the new values)."""
    pg = conn.dialect.name == "postgresql"
    js = (lambda p: f"CAST(:{p} AS JSON)") if pg else (lambda p: f":{p}")
    conn.execute(text("UPDATE rescan_grants SET origin = 'intern' WHERE origin = 'student'"))
    conn.execute(text("UPDATE room_bookings SET booked_by_role = 'intern' WHERE booked_by_role = 'student'"))
    for aid, aud in conn.execute(text("SELECT id, audience FROM assessments WHERE audience IS NOT NULL")).all():
        a = json.loads(aud) if isinstance(aud, str) else aud
        if isinstance(a, dict) and a.get("mode") == "students":
            a["mode"] = "interns"
            conn.execute(text(f"UPDATE assessments SET audience = {js('a')} WHERE id = :i"), {"a": json.dumps(a), "i": aid})
    row = conn.execute(text("SELECT value FROM app_settings WHERE key = 'onboarding_delivery'")).first()
    if row:
        v = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        if isinstance(v, str):
            v = json.loads(v)
        fm = (v or {}).get("id_formats") or {}
        if "student" in fm and "intern" not in fm:
            fm["intern"] = fm.pop("student")
            if fm["intern"].get("prefix") == "AISSTU":
                fm["intern"]["prefix"] = "AISINT"
            conn.execute(text(f"UPDATE app_settings SET value = {js('v')} WHERE key = 'onboarding_delivery'"),
                         {"v": json.dumps(v)})


# --------------------------------------------------------------------------- PostgreSQL
def _pg(engine) -> bool:
    with engine.begin() as conn:
        has_old = conn.execute(text("SELECT to_regclass('student_profiles') IS NOT NULL")).scalar()
        old_role = conn.execute(text("SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_user_role' "
                                     "AND pg_get_constraintdef(oid) LIKE '%student%')")).scalar()
        if not has_old and not old_role:
            return False                                       # already migrated (or a new database)
        conn.execute(text("SELECT pg_advisory_xact_lock(724101)"))
        if conn.execute(text("SELECT to_regclass('student_profiles') IS NOT NULL AND "
                             "to_regclass('intern_profiles') IS NOT NULL")).scalar():
            # A start with the new models but without this migration created an empty intern_profiles table.
            n_old = conn.execute(text("SELECT count(*) FROM student_profiles")).scalar()
            n_new = conn.execute(text("SELECT count(*) FROM intern_profiles")).scalar()
            if n_new == 0:
                conn.execute(text("DROP TABLE intern_profiles"))
            elif n_old == 0:
                conn.execute(text("DROP TABLE student_profiles"))
            else:
                raise RuntimeError("both student_profiles and intern_profiles hold rows; resolve manually")
        if conn.execute(text("SELECT to_regclass('student_profiles') IS NOT NULL")).scalar():
            conn.execute(text("ALTER TABLE student_profiles RENAME TO intern_profiles"))
        for table, old, new in COLUMN_RENAMES:
            cols = {r[0] for r in conn.execute(text("SELECT column_name FROM information_schema.columns WHERE "
                                                    "table_schema = current_schema() AND table_name = :t"), {"t": table})}
            if old in cols and new not in cols:
                conn.execute(text(f'ALTER TABLE {table} RENAME COLUMN {old} TO {new}'))
        for old, new in INDEX_RENAMES:
            if conn.execute(text("SELECT to_regclass(:o) IS NOT NULL AND to_regclass(:n) IS NULL"),
                            {"o": old, "n": new}).scalar():
                conn.execute(text(f"ALTER INDEX {old} RENAME TO {new}"))
        conn.execute(text("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_user_role"))
        conn.execute(text("UPDATE users SET role = 'intern' WHERE role = 'student'"))
        conn.execute(text("ALTER TABLE users ADD CONSTRAINT ck_user_role CHECK "
                          "(role IN ('admin','employee','trainer','intern','tech_support'))"))
        conn.execute(text("ALTER TABLE collection_forms DROP CONSTRAINT IF EXISTS ck_collection_audience"))
        conn.execute(text("UPDATE collection_forms SET audience = 'intern' WHERE audience = 'student'"))
        conn.execute(text("ALTER TABLE collection_forms ADD CONSTRAINT ck_collection_audience CHECK "
                          "(audience IN ('employee','intern'))"))
        _data_updates(conn)
        # Force the schema upgrade path on this start (new columns for intern_profiles etc.).
        conn.execute(text("DELETE FROM app_settings WHERE key = 'schema_fingerprint'"))
    log.warning("Migrated student terminology to intern (PostgreSQL)")
    return True


# --------------------------------------------------------------------------- SQLite
_ROLE = re.compile(r"CHECK\s*\(\s*role\s+IN\s*\([^)]*\)\s*\)", re.I)
_AUD = re.compile(r"CHECK\s*\(\s*audience\s+IN\s*\([^)]*\)\s*\)", re.I)


def _sqlite_rebuild(cur, table: str, pattern, new_check: str, update_sql: str) -> None:
    sql = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
    new_sql = pattern.sub(f"CHECK ({new_check})", sql, count=1)
    new_sql = re.sub(rf'^CREATE TABLE\s+"?{table}"?', f"CREATE TABLE {table}__new", new_sql, count=1, flags=re.I)
    indexes = [r[0] for r in cur.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? "
                                         "AND sql IS NOT NULL", (table,))]
    triggers = [r[0] for r in cur.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,))]
    before = cur.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    cur.execute(new_sql)
    cols = ", ".join(f'"{r[1]}"' for r in cur.execute(f"PRAGMA table_info({table})"))
    cur.execute(f"INSERT INTO {table}__new ({cols}) SELECT {update_sql} FROM {table}")
    cur.execute(f"DROP TABLE {table}")
    cur.execute(f"ALTER TABLE {table}__new RENAME TO {table}")
    for ddl in indexes + triggers:
        cur.execute(ddl)
    after = cur.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    if after != before:
        raise RuntimeError(f"{table} rebuild changed the row count ({before} -> {after})")


def _select_with(cur, table: str, column: str, expr: str) -> str:
    return ", ".join(expr if r[1] == column else f'"{r[1]}"' for r in cur.execute(f"PRAGMA table_info({table})"))


def _sqlite(engine) -> bool:
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        names = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        users_sql = (cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone() or [""])[0]
        if "student_profiles" not in names and "'student'" not in users_sql:
            return False
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("PRAGMA legacy_alter_table=OFF")         # RENAME also updates references in other tables
        cur.execute("BEGIN IMMEDIATE")
        try:
            if "student_profiles" in names and "intern_profiles" in names:
                # A start with the new models but without this migration created an empty intern_profiles table.
                n_old = cur.execute("SELECT count(*) FROM student_profiles").fetchone()[0]
                n_new = cur.execute("SELECT count(*) FROM intern_profiles").fetchone()[0]
                if n_new == 0:
                    cur.execute("DROP TABLE intern_profiles")
                    names.discard("intern_profiles")
                elif n_old == 0:
                    cur.execute("DROP TABLE student_profiles")
                    names.discard("student_profiles")
                else:
                    raise RuntimeError("both student_profiles and intern_profiles hold rows; resolve manually")
            if "student_profiles" in names and "intern_profiles" not in names:
                cur.execute("ALTER TABLE student_profiles RENAME TO intern_profiles")
                names.add("intern_profiles")
                names.discard("student_profiles")
            for table, old, new in COLUMN_RENAMES:
                if table not in names:
                    continue
                cols = {r[1] for r in cur.execute(f"PRAGMA table_info({table})")}
                if old in cols and new not in cols:
                    cur.execute(f"ALTER TABLE {table} RENAME COLUMN {old} TO {new}")
            if "users" in names and _ROLE.search(users_sql) and "'student'" in users_sql:
                _sqlite_rebuild(cur, "users", _ROLE, "role IN ('admin','employee','trainer','intern','tech_support')",
                                _select_with(cur, "users", "role",
                                             "CASE role WHEN 'student' THEN 'intern' ELSE role END"))
            if "collection_forms" in names:
                cf = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='collection_forms'").fetchone()[0]
                if "'student'" in cf:
                    _sqlite_rebuild(cur, "collection_forms", _AUD, "audience IN ('employee','intern')",
                                    _select_with(cur, "collection_forms", "audience",
                                                 "CASE audience WHEN 'student' THEN 'intern' ELSE audience END"))
            problems = cur.execute("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise RuntimeError(f"foreign key check failed: {problems[:3]}")
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
        finally:
            cur.execute("PRAGMA foreign_keys=ON")
    finally:
        raw.close()
    with engine.begin() as conn:                            # value updates (constraints now allow them)
        _data_updates(conn)
    log.warning("Migrated student terminology to intern (SQLite)")
    return True


def migrate(engine) -> bool:
    """Returns True when something was migrated. Safe to call on every start."""
    name = engine.url.get_backend_name()
    with engine.connect() as conn:                           # brand-new database: nothing to migrate
        if name == "sqlite":
            if not conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'")).first():
                return False
        elif not conn.execute(text("SELECT to_regclass('users') IS NOT NULL")).scalar():
            return False
    return _pg(engine) if name == "postgresql" else _sqlite(engine) if name == "sqlite" else False
