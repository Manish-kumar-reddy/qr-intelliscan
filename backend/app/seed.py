"""Development-only demo data. Disabled automatically when APP_ENV=production.

Everything here is written into the database, so dashboards always read real records.
Run manually:  python -m app.seed
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import SessionLocal, create_schema
from .services.company import get_company
from .models import (
    Assessment, AnswerOption, AttendanceRecord, Employee, InternProfile, MeetingRoom, OfficeLocation, Question,
    RoomBooking, Submission, User,
)
from .security import hash_password
from .utils import audit, get_setting, local_now, now_utc, parse_to_utc, set_setting

DEMO_ACCOUNTS = [
    ("admin", "Demo Admin", "admin"),
    ("employee", "Demo Employee", "employee"),
    ("trainer", "Demo Trainer", "trainer"),
    ("intern", "Demo Intern", "intern"),
]

SAMPLE_EMPLOYEES = [
    ("Aarav Sharma", "Senior Software Engineer", "Engineering"),
    ("Priya Reddy", "Product Designer", "Design"),
    ("Rohan Mehta", "Machine Learning Engineer", "AI & Data"),
    ("Sneha Iyer", "HR Business Partner", "People"),
    ("Vikram Nair", "Engineering Manager", "Engineering"),
    ("Ananya Gupta", "Data Analyst", "AI & Data"),
    ("Karthik Rao", "DevOps Engineer", "Engineering"),
    ("Meera Pillai", "Account Executive", "Sales"),
    ("Arjun Verma", "Finance Associate", "Finance"),
    ("Divya Menon", "QA Engineer", "Engineering"),
    ("Siddharth Joshi", "Operations Lead", "Operations"),
]

SAMPLE_INTERNS = ["Rahul Kumar", "Pooja Singh", "Aditya Patel", "Kavya Shetty", "Nikhil Das", "Ishita Bose",
                   "Manoj Yadav", "Sanjana Kapoor"]

SAMPLE_ROOMS = [
    ("Board Room", "B-301", "3", 16, ["Video conferencing", "Projector", "Whiteboard", "Speakerphone"]),
    ("Huddle Space", "H-204", "2", 4, ["TV screen", "Whiteboard"]),
    ("Innovation Lab", "L-105", "1", 10, ["Projector", "Whiteboard", "Video conferencing"]),
]

PYTHON_QUESTIONS = [
    ("Which keyword defines a function in Python?", ["function", "def", "define", "func"], 1,
     "Functions are declared with the def keyword."),
    ("What is the output of len([1, 2, 3])?", ["2", "3", "4", "Error"], 1, "len() returns the number of items."),
    ("Which data type is immutable?", ["list", "dict", "tuple", "set"], 2, "Tuples cannot be modified in place."),
    ("How do you start a single-line comment?", ["//", "#", "--", "/*"], 1, "Python comments begin with #."),
    ("Which method adds an item to the end of a list?", ["add()", "push()", "append()", "insert_end()"], 2,
     "list.append(x) adds x at the end."),
]

DS_QUESTIONS = [
    ("Which structure follows First-In-First-Out order?", ["Stack", "Queue", "Tree", "Graph"], 1,
     "Queues dequeue the oldest element first."),
    ("Average lookup time in a hash table is…", ["O(1)", "O(log n)", "O(n)", "O(n log n)"], 0,
     "Hashing gives constant average-time lookups."),
    ("A binary tree node has at most how many children?", ["1", "2", "3", "Unlimited"], 1,
     "By definition each node has at most two children."),
    ("Which traversal of a BST yields sorted order?", ["Pre-order", "Post-order", "In-order", "Level-order"], 2,
     "In-order visits left, root, right."),
]


def _user(db: Session, username: str, name: str, role: str, password: str) -> User:
    u = db.scalar(select(User).where(User.username == username))
    if not u:
        u = User(username=username, full_name=name, role=role, password_hash=hash_password(password))
        db.add(u)
        db.flush()
    return u


def _assessment(db: Session, creator: User, title: str, topic: str, items, *, status: str, starts: datetime,
                ends: datetime | None, released: bool = False, difficulty: str = "easy") -> Assessment:
    a = Assessment(title=title, topic=topic, difficulty=difficulty, status=status, starts_at=starts, ends_at=ends,
                   results_released=released, created_by=creator.id, creation_mode="manual",
                   description=f"Sample {topic} assessment for demonstration.",
                   published_at=starts if status != "draft" else None)
    for i, (text, opts, correct, expl) in enumerate(items):
        q = Question(position=i, text=text, explanation=expl, source="manual")
        q.options = [AnswerOption(position=j, text=o, is_correct=j == correct) for j, o in enumerate(opts)]
        a.questions.append(q)
    db.add(a)
    db.flush()
    return a


def ensure_demo_accounts(db: Session) -> None:
    pw = get_settings().demo_password
    upgrade_demo_intern(db)                     # rename a legacy 'student' first, so 'intern' is never duplicated
    for username, name, role in DEMO_ACCOUNTS:
        _user(db, username, name, role, pw)
    emp_user = db.scalar(select(User).where(User.username == "employee"))
    if emp_user and not emp_user.employee:
        db.add(Employee(employee_code="EMP-0999", user_id=emp_user.id, full_name=emp_user.full_name,
                        designation="Software Engineer", department="Engineering",
                        work_email="employee@company.example", joined_on=date.today() - timedelta(days=200)))
    upgrade_demo_intern(db)
    db.flush()


DEMO_INTERN_NAMES = ("Demo Student", "Demo Intern")


def upgrade_demo_intern(db: Session) -> bool:
    """Idempotent, safe on every start-up (production included); returns True when something changed.

    1. Databases seeded before the Student -> Intern rename have the demo account 'student' / "Demo Student". It is
       renamed in place to 'intern' / "Demo Intern": same row, so its password, answers and history stay. (Signing
       in as 'student' still works: see routers/auth.py.) Only that demo account is touched, and never when an
       'intern' user already exists, so no duplicate is created.
    2. The demo intern gets a complete intern record with the next AISINT ID and its own QR token. Every detail is
       demo data and says so (college "Demo data - not a real person").
    No other account is changed and nothing is e-mailed.
    """
    from .services import idgen
    changed = False
    intern_user = db.scalar(select(User).where(User.username == "intern"))
    old = db.scalar(select(User).where(User.username == "student", User.role == "intern",
                                       User.full_name.in_(DEMO_INTERN_NAMES)))
    if old is not None and intern_user is None:
        old.username, old.full_name = "intern", "Demo Intern"
        audit(db, None, "demo.intern_renamed", "Demo account 'student' renamed to 'intern' (Demo Intern)",
              entity_type="user", entity_id=old.id)
        db.flush()
        intern_user, changed = old, True
    if (intern_user is not None and intern_user.role == "intern" and intern_user.full_name in DEMO_INTERN_NAMES
            and not db.scalar(select(InternProfile.id).where(InternProfile.user_id == intern_user.id))):
        intern_user.full_name = "Demo Intern"
        code = idgen.allocate(db, "intern", check_username=False)
        today = local_now().date()
        db.add(InternProfile(user_id=intern_user.id, intern_code=code, full_name="Demo Intern", program="",
                             department="Engineering", designation="Software Engineering Intern (Demo)",
                             institution="Demo data - not a real person", batch="Demo",
                             joined_on=today - timedelta(days=30), end_on=today + timedelta(days=150)))
        db.flush()
        audit(db, None, "demo.intern_linked", f"Demo intern record {code} created (demo data)", entity_type="user",
              entity_id=intern_user.id)
        changed = True
    return changed


def seed(db: Session) -> None:
    s = get_settings()
    if s.is_production and get_setting(db, "demo_seeded"):   # cloud trial: seeded once; keep restarts fast
        return
    ensure_demo_accounts(db)
    if get_setting(db, "demo_seeded"):
        db.commit()
        return
    rng = random.Random(42)
    today = local_now().date()

    # --- company: never invented. A new database starts from the verified profile bundled in
    # app/assets/brand/company_profile.json (see services/company.get_company); existing values are never changed.
    get_company(db)

    # --- employees ----------------------------------------------------------------------------------
    existing = db.scalar(select(func.count(Employee.id)))
    for i, (name, title, dept) in enumerate(SAMPLE_EMPLOYEES):
        code = f"EMP-{1101 + i:04d}"
        if db.scalar(select(Employee).where(Employee.employee_code == code)):
            continue
        email = name.lower().replace(" ", ".") + "@example.com"
        db.add(Employee(employee_code=code, full_name=name, designation=title, department=dept, work_email=email,
                        work_phone=f"+91 98{rng.randint(10000000, 99999999)}", show_phone_public=i % 3 == 0,
                        joined_on=today - timedelta(days=rng.randint(60, 900))))
    for e in db.scalars(select(Employee).where(Employee.department == "General")):
        e.department = "Engineering" if e.designation.lower().find("intern") < 0 else "AI & Data"
    db.flush()

    # --- attendance history (past 20 working days, never today) --------------------------------------
    windows = get_setting(db, "attendance_windows")
    working_days = get_setting(db, "working_days")
    emps = list(db.scalars(select(Employee).where(Employee.is_active.is_(True))))
    d, filled = today - timedelta(days=1), 0
    while filled < 20:
        if d.weekday() in working_days:
            filled += 1
            for e in emps:
                if e.joined_on and d < e.joined_on:
                    continue
                roll = rng.random()
                n = 3 if roll < 0.72 else (2 if roll < 0.84 else (1 if roll < 0.92 else 0))
                for w in rng.sample(windows, n):
                    h, m = map(int, w["start"].split(":"))
                    local = datetime.combine(d, time(h, m)) + timedelta(minutes=rng.randint(0, 27),
                                                                        seconds=rng.randint(0, 59))
                    flagged = rng.random() < 0.03
                    db.add(AttendanceRecord(employee_id=e.id, work_date=d, window=w["key"],
                                            scanned_at=parse_to_utc(local), location_status="flagged" if flagged
                                            else "verified", distance_m=rng.uniform(5, 60) if not flagged else 420,
                                            accuracy_m=rng.uniform(8, 35), note="Demo data"))
        d -= timedelta(days=1)

    # --- rooms --------------------------------------------------------------------------------------
    for r in db.scalars(select(MeetingRoom)):
        if not r.facilities:
            r.facilities = ["Whiteboard", "TV screen"] if r.capacity <= 10 else ["Projector", "Video conferencing",
                                                                                   "Whiteboard"]
        r.floor = r.floor or "1"
    for name, number, floor, cap, fac in SAMPLE_ROOMS:
        if not db.scalar(select(MeetingRoom).where(MeetingRoom.room_number == number)):
            db.add(MeetingRoom(name=name, room_number=number, floor=floor, capacity=cap, facilities=fac))
    db.flush()

    admin = db.scalar(select(User).where(User.username == "admin"))
    rooms = list(db.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True))))
    purposes = ["Sprint planning", "Client demo", "Design review", "1:1 sync", "Hiring panel", "Architecture review",
                "Quarterly business review", "Team stand-up"]
    for offset in range(-7, 3):
        day = today + timedelta(days=offset)
        if day.weekday() not in working_days:
            continue
        for r in rooms:
            for hour in (10, 12, 15, 16):
                if rng.random() < 0.38:
                    start = parse_to_utc(datetime.combine(day, time(hour, 0)))
                    if offset >= 0 and start < now_utc():
                        continue
                    end = start + timedelta(minutes=rng.choice([30, 60, 60, 90]))
                    clash = db.scalar(select(RoomBooking.id).where(
                        RoomBooking.room_id == r.id, RoomBooking.status == "confirmed",
                        RoomBooking.start_at < end, RoomBooking.end_at > start))
                    if not clash:
                        db.add(RoomBooking(room_id=r.id, purpose=rng.choice(purposes), start_at=start, end_at=end,
                                           organizer=rng.choice(SAMPLE_EMPLOYEES)[0],
                                           attendees=min(r.capacity, rng.randint(2, 8)), created_by=admin.id))
                        db.flush()

    # --- interns & assessments ------------------------------------------------------------------------
    interns = [_user(db, f"intern{i + 1:02d}", n, "intern", s.demo_password) for i, n in enumerate(SAMPLE_INTERNS)]
    demo_intern = db.scalar(select(User).where(User.username == "intern"))
    trainer = db.scalar(select(User).where(User.username == "trainer"))
    now = now_utc()
    py = _assessment(db, trainer, "Python Fundamentals Quiz", "Python Programming", PYTHON_QUESTIONS,
                     status="published", starts=now - timedelta(hours=1), ends=now + timedelta(days=7))
    ds = _assessment(db, trainer, "Data Structures Basics", "Data Structures", DS_QUESTIONS, status="closed",
                     starts=now - timedelta(days=5), ends=now - timedelta(days=4), released=True,
                     difficulty="medium")
    _assessment(db, trainer, "Machine Learning Concepts (draft)", "Machine Learning",
                [("Which algorithm is used for classification?", ["Linear regression", "Logistic regression",
                                                                  "K-means", "PCA"], 1,
                  "Logistic regression predicts class probabilities.")], status="draft", starts=now, ends=None,
                difficulty="medium")

    def answer(a: Assessment, intern: User, skill: float, when: datetime, only=None):
        for q in a.questions[:only]:
            correct = next(o for o in q.options if o.is_correct)
            opt = correct if rng.random() < skill else rng.choice([o for o in q.options if not o.is_correct])
            db.add(Submission(assessment_id=a.id, question_id=q.id, option_id=opt.id, intern_id=intern.id,
                              is_correct=opt.is_correct, submitted_at=when + timedelta(seconds=rng.randint(10, 900))))

    for st in interns:
        answer(ds, st, rng.uniform(0.45, 0.95), ds.starts_at)
    answer(ds, demo_intern, 0.8, ds.starts_at)
    for st in interns[:5]:  # live assessment in progress; demo 'intern' left free to try it
        answer(py, st, rng.uniform(0.5, 0.95), py.starts_at, only=rng.randint(2, 5))

    # --- office geofence from .env (legacy config) ---------------------------------------------------
    if s.office_lat is not None and s.office_lon is not None and not db.scalar(select(OfficeLocation.id)):
        db.add(OfficeLocation(name="Head Office", latitude=s.office_lat, longitude=s.office_lon,
                              radius_m=s.office_radius))

    set_setting(db, "demo_seeded", {"at": now.isoformat(), "employees_before": existing})
    audit(db, None, "system.seed", "Loaded development demo data (employees, rooms, bookings, assessments)")
    db.commit()


if __name__ == "__main__":
    create_schema()
    with SessionLocal() as session:
        seed(session)
    print("Demo data ready.")
