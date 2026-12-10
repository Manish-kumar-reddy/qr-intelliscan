"""Import data from the original prototype database (intelliscan.db) into the new schema.

The legacy file is opened read-only and never modified. Legacy QR codes keep working because the
original employee/room/option codes are reused as the new QR tokens.

Run manually:  python -m app.migrate_legacy [path/to/intelliscan.db]
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import SessionLocal, create_schema
from .models import (
    AnswerOption, Assessment, AttendanceRecord, CompanyInfo, Employee, MeetingRoom, Question, RoomBooking,
    Submission, User,
)
from .utils import audit, get_setting, parse_to_utc, set_setting


def _split(value) -> list[str]:
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x.strip() for x in re.split(r"[,\n;]", str(value or "")) if x.strip()]


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate(db: Session, legacy_path: Path) -> dict:
    if get_setting(db, "legacy_migrated"):
        return {"skipped": "already migrated"}
    conn = sqlite3.connect(f"file:{legacy_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    tables = _tables(conn)
    if "users" not in tables or "salt" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}:
        conn.close()
        return {"skipped": "not a legacy database"}

    stats = {"users": 0, "employees": 0, "rooms": 0, "bookings": 0, "questions": 0, "submissions": 0,
             "attendance": 0}
    user_map: dict[int, User] = {}
    emp_map: dict[int, Employee] = {}
    seq = 1001
    for row in conn.execute("SELECT * FROM users ORDER BY id"):
        existing = db.scalar(select(User).where(User.username == row["username"]))
        if existing:
            user_map[row["id"]] = existing
            continue
        u = User(username=row["username"], full_name=row["name"], role=row["role"],
                 password_hash=f"pbkdf2_sha256$200000${row['salt']}${row['hash']}")
        db.add(u)
        db.flush()
        user_map[row["id"]] = u
        stats["users"] += 1
        if row["role"] == "employee":
            e = Employee(employee_code=f"EMP-{seq:04d}", user_id=u.id, full_name=row["name"],
                         designation=row["designation"] or "Employee", department="General",
                         qr_token=row["code"], joined_on=None)
            seq += 1
            db.add(e)
            db.flush()
            emp_map[row["id"]] = e
            stats["employees"] += 1

    if "company" in tables:
        r = conn.execute("SELECT data FROM company LIMIT 1").fetchone()
        if r and not db.get(CompanyInfo, 1):
            data = json.loads(r["data"])
            contact = str(data.get("contact") or "")
            db.add(CompanyInfo(
                id=1, name=data.get("name") or "Your Company",
                services=_split(data.get("services")),
                branches=[{"city": b, "address": ""} for b in _split(data.get("branches"))],
                hiring=[{"role": h, "openings": 1, "notes": ""} for h in _split(data.get("hiring"))],
                contact_email=contact if "@" in contact else None,
                contact_phone=contact if contact and "@" not in contact else None,
            ))

    room_map: dict[int, MeetingRoom] = {}
    if "rooms" in tables:
        for row in conn.execute("SELECT * FROM rooms ORDER BY id"):
            r = MeetingRoom(name=row["name"], room_number=f"R-{100 + row['id']}", capacity=row["capacity"] or 4,
                            qr_token=row["code"], facilities=[])
            db.add(r)
            db.flush()
            room_map[row["id"]] = r
            stats["rooms"] += 1

    if "bookings" in tables:
        for row in conn.execute("SELECT * FROM bookings"):
            if row["room"] in room_map and row["uid"] in user_map:
                db.add(RoomBooking(room_id=room_map[row["room"]].id, purpose=row["purpose"] or "Meeting",
                                   start_at=parse_to_utc(row["start"]), end_at=parse_to_utc(row["end"]),
                                   created_by=user_map[row["uid"]].id))
                stats["bookings"] += 1

    if "questions" in tables and conn.execute("SELECT count(*) FROM questions").fetchone()[0]:
        admin = db.scalar(select(User).where(User.role == "admin"))
        a = Assessment(title="Imported questions (prototype)", status="published", creation_mode="manual",
                       created_by=admin.id, published_at=datetime.utcnow())
        db.add(a)
        db.flush()
        qmap = {}
        for i, row in enumerate(conn.execute("SELECT * FROM questions ORDER BY id")):
            q = Question(assessment_id=a.id, position=i, text=row["question"])
            db.add(q)
            db.flush()
            qmap[row["id"]] = (q, {})
            for o in conn.execute("SELECT * FROM options WHERE qid=? ORDER BY idx", (row["id"],)):
                opt = AnswerOption(question_id=q.id, position=o["idx"], text=o["label"],
                                   is_correct=o["idx"] == row["correct"], qr_token=o["code"])
                db.add(opt)
                db.flush()
                qmap[row["id"]][1][o["idx"]] = opt
            stats["questions"] += 1
        for row in conn.execute("SELECT * FROM answers"):
            q, opts = qmap.get(row["qid"], (None, {}))
            opt = opts.get(row["idx"])
            if q and opt and row["uid"] in user_map:
                db.add(Submission(assessment_id=a.id, question_id=q.id, option_id=opt.id,
                                  student_id=user_map[row["uid"]].id, is_correct=opt.is_correct,
                                  submitted_at=parse_to_utc(row["stamp"])))
                stats["submissions"] += 1

    if "attendance" in tables:
        for row in conn.execute("SELECT * FROM attendance"):
            e = emp_map.get(row["uid"])
            if e:
                db.add(AttendanceRecord(employee_id=e.id, work_date=date.fromisoformat(row["day"]),
                                        window=str(row["slot"]).lower(), scanned_at=parse_to_utc(row["stamp"]),
                                        latitude=row["lat"], longitude=row["lon"], accuracy_m=row["accuracy"],
                                        location_status="verified", note="Imported from prototype"))
                stats["attendance"] += 1
    conn.close()
    set_setting(db, "legacy_migrated", {"source": str(legacy_path), "at": datetime.utcnow().isoformat(),
                                        "stats": stats})
    audit(db, None, "system.migration", f"Imported legacy prototype data: {stats}", details=stats)
    db.commit()
    return stats


if __name__ == "__main__":
    from .config import get_settings

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else get_settings().legacy_db
    create_schema()
    with SessionLocal() as session:
        print(migrate(session, path))
