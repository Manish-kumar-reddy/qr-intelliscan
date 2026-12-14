"""Relational schema for QR IntelliScan.

All datetimes are stored as naive UTC. Dates for attendance are office-local (IST) calendar dates.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String,
    Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_token() -> str:
    """Unguessable, URL-safe identifier used inside QR codes (~128 bits)."""
    return secrets.token_urlsafe(16)


# tech_support is optional: only an administrator can create or assign it (see routers/users.py).
ROLES = ("admin", "employee", "trainer", "intern", "tech_support")
ROLE_CHECK = "role IN ('admin','employee','trainer','intern','tech_support')"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(ROLE_CHECK, name="ck_user_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Tokens issued before this moment are rejected (set on password change / admin reset).
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Accounts created by bulk onboarding start with a temporary password that must be changed at first sign-in.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    temp_password_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    employee: Mapped["Employee | None"] = relationship(back_populates="user", uselist=False)


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    full_name: Mapped[str] = mapped_column(String(120), index=True)
    designation: Mapped[str] = mapped_column(String(120))
    department: Mapped[str] = mapped_column(String(80), index=True)
    branch: Mapped[str | None] = mapped_column(String(120))
    work_email: Mapped[str | None] = mapped_column(String(160))
    work_phone: Mapped[str | None] = mapped_column(String(40))
    # Confidential (never exposed on the public profile)
    personal_phone: Mapped[str | None] = mapped_column(String(40))
    show_email_public: Mapped[bool] = mapped_column(Boolean, default=True)
    show_phone_public: Mapped[bool] = mapped_column(Boolean, default=False)
    # A personal mailbox (gmail.com, outlook.com, ...) is never shown publicly unless an administrator approves it.
    personal_email_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Photo on the public QR verification page (the ID card always shows it).
    show_photo_public: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    photo_path: Mapped[str | None] = mapped_column(String(255))
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)
    joined_on: Mapped[date | None] = mapped_column(Date)
    # Confidential health detail: administrators and the employee only; never public, never on cards or exports.
    blood_group: Mapped[str | None] = mapped_column(String(24))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    user: Mapped[User | None] = relationship(back_populates="employee")


class CompanyInfo(Base):
    __tablename__ = "company_info"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    tagline: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(160))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    headquarters: Mapped[str | None] = mapped_column(String(200))
    # Headcount reported by management (may include people not yet registered in the system).
    reported_headcount: Mapped[int | None] = mapped_column(Integer)
    branches: Mapped[list] = mapped_column(JSON, default=list)   # [{city, address}]
    services: Mapped[list] = mapped_column(JSON, default=list)   # [str]
    hiring: Mapped[list] = mapped_column(JSON, default=list)     # [{role, openings|null, notes}]
    legal_name: Mapped[str | None] = mapped_column(String(200))
    mission: Mapped[str | None] = mapped_column(Text)
    vision: Mapped[str | None] = mapped_column(Text)
    careers_url: Mapped[str | None] = mapped_column(String(300))
    products: Mapped[list | None] = mapped_column(JSON, default=list)       # [{name, description, url}]
    social_links: Mapped[list | None] = mapped_column(JSON, default=list)   # [{platform, url}]
    # Branding images: "builtin:<file>" (bundled), "branding/<hex>.png" (uploaded) or empty. See services/branding.py
    logo_path: Mapped[str | None] = mapped_column(String(255))
    logo_dark_path: Mapped[str | None] = mapped_column(String(255))
    icon_path: Mapped[str | None] = mapped_column(String(255))
    # Public QR profile: the employee count is private unless an administrator approves it.
    show_headcount_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    public_sections: Mapped[dict | None] = mapped_column(JSON)              # {section: bool}; missing = shown
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AIProposal(Base):
    """AI-prepared change set awaiting administrator approval."""
    __tablename__ = "ai_proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # company_update
    instruction: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|applied|rejected
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(80))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


class OfficeLocation(Base):
    __tablename__ = "office_locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    radius_m: Mapped[float] = mapped_column(Float, default=150)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("employee_id", "work_date", "window", name="uq_attendance_once_per_window"),
        Index("ix_attendance_date", "work_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    work_date: Mapped[date] = mapped_column(Date)
    window: Mapped[str] = mapped_column(String(16))  # morning|afternoon|evening
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # server time (UTC)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    distance_m: Mapped[float | None] = mapped_column(Float)
    office_id: Mapped[int | None] = mapped_column(ForeignKey("office_locations.id", ondelete="SET NULL"))
    location_status: Mapped[str] = mapped_column(String(16))  # verified|flagged
    note: Mapped[str | None] = mapped_column(String(255))

    employee: Mapped[Employee] = relationship()


class InternAttendanceRecord(Base):
    """One intern checkpoint scan (same rules as employee attendance; separate table, separate schedule)."""
    __tablename__ = "intern_attendance_records"
    __table_args__ = (
        UniqueConstraint("intern_id", "work_date", "window", name="uq_intern_attendance_once_per_window"),
        Index("ix_intern_attendance_date", "work_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    intern_id: Mapped[int] = mapped_column(ForeignKey("intern_profiles.id", ondelete="CASCADE"), index=True)
    work_date: Mapped[date] = mapped_column(Date)
    window: Mapped[str] = mapped_column(String(16))
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # server time (UTC)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    distance_m: Mapped[float | None] = mapped_column(Float)
    office_id: Mapped[int | None] = mapped_column(ForeignKey("office_locations.id", ondelete="SET NULL"))
    location_status: Mapped[str] = mapped_column(String(16))  # verified|flagged
    note: Mapped[str | None] = mapped_column(String(255))

    intern: Mapped["InternProfile"] = relationship()


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    topic: Mapped[str | None] = mapped_column(String(160))
    difficulty: Mapped[str | None] = mapped_column(String(16))
    creation_mode: Mapped[str] = mapped_column(String(16), default="manual")  # manual|ai_assisted|ai_generated
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)  # draft|published|closed
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime)
    results_released: Mapped[bool] = mapped_column(Boolean, default=False)
    # self_paced: interns answer any question while the assessment is open.
    # live: the trainer starts each question; it accepts answers only until its countdown reaches 00:00.
    delivery: Mapped[str] = mapped_column(String(16), default="self_paced", server_default="self_paced")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Reusable assessments: every run ("session") is its own row with its own copy of the questions, QR tokens,
    # timers, participants, answers, rescans and result release. Sessions of the same assessment share series_id
    # (the id of the first session); a stand-alone assessment has series_id NULL and counts as session 1.
    series_id: Mapped[int | None] = mapped_column(Integer, index=True)
    session_no: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    session_label: Mapped[str | None] = mapped_column(String(120))       # e.g. "Class A - Monday"
    # Who may take this session: NULL = every active intern, or {"mode": "batches" | "programs" | "interns",
    # "values": [...]} (intern profile batch / programme names, or user ids).
    audience: Mapped[dict | None] = mapped_column(JSON)
    # qr: answers are scanned from option QR codes. mobile: the whole exam is taken on the participant's phone.
    mode: Mapped[str] = mapped_column(String(16), default="qr", server_default="qr")
    # Exam and monitoring settings (services/exam_settings.py). NULL = created before they existed: QR answers work
    # exactly as before and nothing is monitored.
    exam_settings: Mapped[dict | None] = mapped_column(JSON)
    announced_at: Mapped[datetime | None] = mapped_column(DateTime)      # participants were told it has started
    # Set when the participant list was fixed (on publishing). From then on assessment_participants decides who takes
    # part, so later changes to a group, class or department do not alter a running assessment. NULL = resolved live.
    participants_frozen_at: Mapped[datetime | None] = mapped_column(DateTime)
    # What the trainer chose to show on the projector: {"question": id or null, "answers": [ids whose correct answer may be
    # shown]}. NULL = nothing chosen: the projector follows the running question.
    projector_view: Mapped[dict | None] = mapped_column(JSON)

    questions: Mapped[list["Question"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", order_by="Question.position"
    )
    creator: Mapped[User] = relationship()


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual|ai_assisted|ai_generated
    # Live countdown. Any duration from 1 s to 99:59 chosen by the trainer; timestamps are server-side UTC.
    time_limit_s: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime)
    # "Scan first, reveal later": when scanning started. opened_at is then the moment the question was revealed.
    scan_opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Imported question papers: key = answer read from the paper, ai_unverified = suggested by AI (a trainer must
    # confirm it before publishing), missing = no answer yet, verified = confirmed by a trainer. NULL = not imported.
    answer_check: Mapped[str | None] = mapped_column(String(16))

    assessment: Mapped[Assessment] = relationship(back_populates="questions")
    options: Mapped[list["AnswerOption"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="AnswerOption.position"
    )


class AnswerOption(Base):
    __tablename__ = "answer_options"
    __table_args__ = (UniqueConstraint("question_id", "position", name="uq_option_position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(String(500))
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    # Random token; reveals nothing about correctness.
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)

    question: Mapped[Question] = relationship(back_populates="options")

    @property
    def letter(self) -> str:
        return chr(65 + self.position)


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("intern_id", "question_id", name="uq_one_answer_per_question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    option_id: Mapped[int] = mapped_column(ForeignKey("answer_options.id", ondelete="CASCADE"))
    intern_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    channel: Mapped[str] = mapped_column(String(16), default="camera")  # camera|link|scanner

    option: Mapped[AnswerOption] = relationship()
    intern: Mapped[User] = relationship()


class RescanGrant(Base):
    """Permission for one intern to replace (or, if they missed it, make) one answer - requested by the intern or
    granted directly by staff. Approval allows exactly one more confirmed submission for that intern, session and
    question; using it records the replacement here, so the original answer stays in the audit history.

    open_key is "<intern>:<question>" while the grant is pending or approved and NULL otherwise; its UNIQUE index
    lets the database itself refuse a second open request or grant for the same answer."""
    __tablename__ = "rescan_grants"

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    intern_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected|expired|used|cancelled
    origin: Mapped[str] = mapped_column(String(16), default="intern")              # intern|staff
    reason: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str | None] = mapped_column(String(300))
    # Individual answer window when the question itself has already closed; NULL = only while the question is open.
    window_until: Mapped[datetime | None] = mapped_column(DateTime)
    original_option_id: Mapped[int | None] = mapped_column(ForeignKey("answer_options.id", ondelete="SET NULL"))
    original_letter: Mapped[str | None] = mapped_column(String(4))
    original_text: Mapped[str | None] = mapped_column(String(500))
    original_submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    replacement_option_id: Mapped[int | None] = mapped_column(ForeignKey("answer_options.id", ondelete="SET NULL"))
    replacement_letter: Mapped[str | None] = mapped_column(String(4))
    replacement_text: Mapped[str | None] = mapped_column(String(500))
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    open_key: Mapped[str | None] = mapped_column(String(64), unique=True)

    intern: Mapped[User] = relationship(foreign_keys=[intern_id])
    decider: Mapped[User | None] = relationship(foreign_keys=[decided_by])
    question: Mapped["Question"] = relationship()
    assessment: Mapped[Assessment] = relationship()


class ParticipantGroup(Base):
    """A class, batch or team. Members may belong to any number of groups."""
    __tablename__ = "participant_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    description: Mapped[str | None] = mapped_column(String(500))
    trainer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)  # owner
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    trainer: Mapped[User | None] = relationship(foreign_keys=[trainer_id])


class GroupMember(Base):
    __tablename__ = "group_members"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_group_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("participant_groups.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AssessmentParticipant(Base):
    """The fixed participant list of a published assessment: one row per person, however many groups named them."""
    __tablename__ = "assessment_participants"
    __table_args__ = (UniqueConstraint("assessment_id", "user_id", name="uq_assessment_participant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    via: Mapped[list | None] = mapped_column(JSON)                     # ["Group: Python A", "Selected"]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # "Not now" / emergency exit before starting: the person may use the rest of the website again and can still start
    # later. Kept when they do, so the trainer sees the reason beside the time they really joined.
    released_at: Mapped[datetime | None] = mapped_column(DateTime)
    release_reason: Mapped[str | None] = mapped_column(String(300))
    camera_exempt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class QuestionScan(Base):
    """"Scan first, reveal later": this person scanned the question's code in time and may answer once it is revealed."""
    __tablename__ = "question_scans"
    __table_args__ = (UniqueConstraint("question_id", "user_id", name="uq_question_scan"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AssessmentAttempt(Base):
    """One person's sitting of one assessment session: exactly one row per person (database-enforced), so a refresh,
    a new login, another tab or another phone always continues the same attempt with the same clock and counts."""
    __tablename__ = "assessment_attempts"
    __table_args__ = (UniqueConstraint("assessment_id", "user_id", name="uq_one_attempt_per_person"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="in_progress", index=True)  # in_progress|submitted|terminated
    # submitted | time_up | assessment_ended | violation_limit | trainer_terminated
    end_reason: Mapped[str | None] = mapped_column(String(24))
    end_note: Mapped[str | None] = mapped_column(String(500))
    ended_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)     # server clock; NULL = QR mode
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    layout: Mapped[dict | None] = mapped_column(JSON)          # question / option order of this person
    # Monitoring
    report_key: Mapped[str] = mapped_column(String(64), default=new_token)   # only allows reporting events
    tab_id: Mapped[str | None] = mapped_column(String(40))                   # the one tab that may answer
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    page_state: Mapped[str] = mapped_column(String(12), default="visible", server_default="visible")
    switch_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    outside_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    warnings: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Incidents per kind, apart from switch_count: {"overlay", "multi_face", "no_face", "obstructed", "camera",
    # "network", "navigation"} -> number. Kept after the detailed events are deleted by the retention rule.
    counters: Mapped[dict | None] = mapped_column(JSON)
    # Live camera (only a status: no picture, video or face data is ever stored)
    camera_consent_at: Mapped[datetime | None] = mapped_column(DateTime)
    camera_state: Mapped[str | None] = mapped_column(String(16))     # live|interrupted|denied|unavailable|starting|off
    camera_faces: Mapped[int | None] = mapped_column(Integer)        # faces counted last; NULL = detector not running
    # Result, fixed when the attempt ends. A decision never changes these numbers.
    correct: Mapped[int | None] = mapped_column(Integer)
    incorrect: Mapped[int | None] = mapped_column(Integer)
    unanswered: Mapped[int | None] = mapped_column(Integer)
    marks: Mapped[float | None] = mapped_column(Float)
    max_marks: Mapped[float | None] = mapped_column(Float)
    percentage: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    # Trainer's decision afterwards: none | approved | flagged | disqualified
    decision: Mapped[str] = mapped_column(String(16), default="none", server_default="none")
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")   # bumped first by every change (row lock)

    assessment: Mapped[Assessment] = relationship()
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    ender: Mapped[User | None] = relationship(foreign_keys=[ended_by])
    decider: Mapped[User | None] = relationship(foreign_keys=[decided_by])


class AttemptAnswer(Base):
    """Autosaved answer of a mobile exam. Copied to `submissions` once, when the attempt ends."""
    __tablename__ = "attempt_answers"
    __table_args__ = (UniqueConstraint("attempt_id", "question_id", name="uq_attempt_question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("assessment_attempts.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    option_id: Mapped[int | None] = mapped_column(ForeignKey("answer_options.id", ondelete="CASCADE"))
    marked: Mapped[bool] = mapped_column(Boolean, default=False)       # "mark for review"
    locked: Mapped[bool] = mapped_column(Boolean, default=False)       # final (revisiting not allowed)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProctorEvent(Base):
    """One monitoring incident. The browser chooses event_uid, and (attempt, event_uid) is unique: re-sending the
    same incident (beacon + retry + reconnect) can only update it, never count it twice.

    category: confirmed = the browser reported that the exam page was hidden or fullscreen was left;
              suspected = weaker sign (focus lost, or the page shrank, while it stayed visible);
              ai = the on-device face detector's opinion (several faces, no face, covered camera): can be wrong;
              camera = the camera itself stopped;  navigation = tried to open another page of this website;
              anomaly = connectivity or technical (heartbeat lost, reload, second tab) - not evidence of cheating.
    What the person did outside the page is unknown to the browser and is never claimed."""
    __tablename__ = "proctor_events"
    __table_args__ = (UniqueConstraint("attempt_id", "event_uid", name="uq_proctor_event_uid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("assessment_attempts.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_uid: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(24))
    category: Mapped[str] = mapped_column(String(12))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    counted: Mapped[bool] = mapped_column(Boolean, default=False)
    number: Mapped[int | None] = mapped_column(Integer)                # 1st, 2nd, ... counted switch of the attempt
    signals: Mapped[list | None] = mapped_column(JSON)                 # browser signals merged into this incident
    tallied: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")   # included in attempt.counters
    details: Mapped[dict | None] = mapped_column(JSON)                 # e.g. {"faces": 2, "low_light": true}
    # Trainer's review of this one event: NULL (open) | reviewed | dismissed (false alarm). Counts are never changed.
    review: Mapped[str | None] = mapped_column(String(12))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    late: Mapped[bool] = mapped_column(Boolean, default=False)         # delivered after reconnecting / after the end
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProctorAction(Base):
    """Append-only record of every warning, termination and decision (automatic ones have no actor)."""
    __tablename__ = "proctor_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("assessment_attempts.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # warning | final_warning | terminated | approved | flagged | disqualified | restored | readmitted | joined_late
    kind: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(500))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("proctor_events.id", ondelete="SET NULL"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)         # the participant acknowledged the warning

    actor: Mapped[User | None] = relationship(foreign_keys=[actor_id])


class MeetingRoom(Base):
    __tablename__ = "meeting_rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    room_number: Mapped[str] = mapped_column(String(32), unique=True)
    floor: Mapped[str | None] = mapped_column(String(32))
    capacity: Mapped[int] = mapped_column(Integer)
    facilities: Mapped[list] = mapped_column(JSON, default=list)
    image_path: Mapped[str | None] = mapped_column(String(255))
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RoomBooking(Base):
    __tablename__ = "room_bookings"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="ck_booking_interval"),
        Index("ix_booking_room_time", "room_id", "start_at", "end_at"),
        Index("ux_room_bookings_ticket_token", "ticket_token", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("meeting_rooms.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(200))
    organizer: Mapped[str | None] = mapped_column(String(120))
    attendees: Mapped[int | None] = mapped_column(Integer)
    start_at: Mapped[datetime] = mapped_column(DateTime)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), default="confirmed")  # confirmed|cancelled
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Snapshot of who booked it, so history stays accurate if the account is later renamed or re-roled.
    booked_by_name: Mapped[str | None] = mapped_column(String(120))
    booked_by_role: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Room entry ticket ("cinema ticket"): an unguessable token printed in the ticket QR as /t/<token>. It carries no
    # personal data; the server looks the booking up on every scan. Issued on first use; "reissue" replaces it, so a
    # copied or leaked QR stops working. NULL for bookings whose ticket was never opened.
    ticket_token: Mapped[str | None] = mapped_column(String(64))
    # "End meeting early": end_at is moved to this moment (the room is released) and the ticket stops working.
    ended_early_at: Mapped[datetime | None] = mapped_column(DateTime)

    room: Mapped[MeetingRoom] = relationship()
    creator: Mapped[User] = relationship(foreign_keys=[created_by])
    canceller: Mapped[User | None] = relationship(foreign_keys=[cancelled_by])


class RoomEntryEvent(Base):
    """One room-entry scan or recorded exit at a meeting-room door. A granted entry means the ticket was valid at that
    moment (digital authorisation only); it is not proof that anyone physically entered or is inside the room.
    kind: entry | exit | reissue. result: granted | denied (entries), recorded (exits, ticket reissues)."""
    __tablename__ = "room_entry_events"
    __table_args__ = (Index("ix_room_entry_room_time", "room_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("meeting_rooms.id", ondelete="SET NULL"))
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("room_bookings.id", ondelete="SET NULL"), index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="entry")
    result: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str] = mapped_column(String(32))
    message: Mapped[str | None] = mapped_column(String(300))
    # SHA-256 prefix of the scanned ticket token (the token itself is never stored in the log). Lets a reissued
    # (revoked) ticket be told apart from a forged one.
    token_hash: Mapped[str | None] = mapped_column(String(32), index=True)
    source: Mapped[str | None] = mapped_column(String(16))          # camera | scanner | manual
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    room: Mapped[MeetingRoom | None] = relationship()
    booking: Mapped[RoomBooking | None] = relationship()
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_id])
    operator: Mapped[User | None] = relationship(foreign_keys=[operator_id])


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(String(300))
    details: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    actor: Mapped[User | None] = relationship()


class ImportBatch(Base):
    """One bulk employee import: who ran it, when, from where, and what happened to every row (no passwords)."""
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(16))            # csv | xlsx | google_sheets
    filename: Mapped[str | None] = mapped_column(String(255))
    total: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    linked: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    results: Mapped[list] = mapped_column(JSON, default=list)        # [{row, status, employee_id, ...}]
    rejected_rows: Mapped[list] = mapped_column(JSON, default=list)  # [{row, values, errors}]

    actor: Mapped[User | None] = relationship()


class InternProfile(Base):
    """QR identity for an intern login (created only when an administrator approves a submission)."""
    __tablename__ = "intern_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    intern_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    program: Mapped[str] = mapped_column(String(120))                # legacy course/programme (kept)
    batch: Mapped[str | None] = mapped_column(String(60))
    institution: Mapped[str | None] = mapped_column(String(160))
    roll_number: Mapped[str | None] = mapped_column(String(40), index=True)
    phone: Mapped[str | None] = mapped_column(String(40))          # confidential: never public
    department: Mapped[str | None] = mapped_column(String(120))
    designation: Mapped[str | None] = mapped_column(String(120))
    joined_on: Mapped[date | None] = mapped_column(Date)            # Date of Joining (printed on the ID card)
    end_on: Mapped[date | None] = mapped_column(Date)               # internship end date (printed on the ID card)
    blood_group: Mapped[str | None] = mapped_column(String(24))     # confidential: never public
    photo_path: Mapped[str | None] = mapped_column(String(255))
    show_photo_public: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User] = relationship()


class CollectionForm(Base):
    """A shareable request for onboarding details (built-in form and/or a Google Form responder link)."""
    __tablename__ = "collection_forms"
    __table_args__ = (CheckConstraint("audience IN ('employee','intern')", name="ck_collection_audience"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    audience: Mapped[str] = mapped_column(String(16), index=True)   # fixed at creation; decides the account role
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=new_token)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    field_config: Mapped[dict] = mapped_column(JSON, default=dict)  # field -> required | optional | hidden
    deadline: Mapped[datetime | None] = mapped_column(DateTime)
    max_responses: Mapped[int | None] = mapped_column(Integer)
    google_form_url: Mapped[str | None] = mapped_column(String(500))
    google_sheet_url: Mapped[str | None] = mapped_column(String(500))
    revocations: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)

    submissions: Mapped[list["FormSubmission"]] = relationship(back_populates="form", cascade="all, delete-orphan",
                                                                passive_deletes=True)


class FormSubmission(Base):
    """Details received through a collection form. Private: visible to administrators only."""
    __tablename__ = "form_submissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    form_id: Mapped[int] = mapped_column(ForeignKey("collection_forms.id", ondelete="CASCADE"), index=True)
    reference: Mapped[str] = mapped_column(String(16), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected
    source: Mapped[str] = mapped_column(String(16), default="form")                 # form | file | google_form
    source_ref: Mapped[str | None] = mapped_column(String(80), index=True)
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    duplicates: Mapped[list] = mapped_column(JSON, default=list)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    photo_path: Mapped[str | None] = mapped_column(String(255))     # PRIVATE store until approval
    photo_public: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    review_note: Mapped[str | None] = mapped_column(String(300))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"))
    intern_id: Mapped[int | None] = mapped_column(ForeignKey("intern_profiles.id", ondelete="SET NULL"))

    form: Mapped[CollectionForm] = relationship(back_populates="submissions")
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewed_by])


class PhotoRequest(Base):
    """An employee's request to change their profile photo. The QR token never changes."""
    __tablename__ = "photo_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    photo_path: Mapped[str | None] = mapped_column(String(255))     # PRIVATE store until approval
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected|cancelled
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)

    employee: Mapped[Employee] = relationship()


# =========================================================================== help desk, monitoring & incidents
TICKET_STATUSES = ("open", "assigned", "in_progress", "waiting_user", "resolved", "closed", "reopened")
INCIDENT_STATUSES = ("open", "investigating", "fix_in_progress", "fixed_pending_verification", "resolved", "closed",
                     "reopened")


class Incident(Base):
    """One underlying system problem. Many error events and many user tickets can point at the same incident, so a
    recurring failure is tracked once while every user keeps their own conversation."""
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(32), index=True)
    module: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="medium")       # low | medium | high | critical
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    source: Mapped[str] = mapped_column(String(16), default="backend")         # backend | frontend | monitor | user
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    affected_versions: Mapped[list] = mapped_column(JSON, default=list)
    fixed_version: Mapped[str | None] = mapped_column(String(32))
    root_cause: Mapped[str | None] = mapped_column(Text)                       # verified cause, written by a person
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    verification_evidence: Mapped[str | None] = mapped_column(Text)
    ai_analysis: Mapped[dict | None] = mapped_column(JSON)                     # suspected only - never "verified"
    ai_analysed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    assignee: Mapped[User | None] = relationship()
    notes: Mapped[list["IncidentNote"]] = relationship(back_populates="incident", cascade="all, delete-orphan",
                                                       order_by="IncidentNote.id")


class IncidentNote(Base):
    __tablename__ = "incident_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16), default="note")    # note | status | fix | verification | ai | system
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="notes")
    author: Mapped[User | None] = relationship()


class ErrorEvent(Base):
    """A sanitized error occurrence (no passwords, tokens, keys, GPS or request bodies)."""
    __tablename__ = "error_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(16), index=True)        # backend | frontend | monitor | integration
    category: Mapped[str] = mapped_column(String(32), index=True)
    module: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="medium")
    status_code: Mapped[int | None] = mapped_column(Integer)
    method: Mapped[str | None] = mapped_column(String(8))
    path: Mapped[str | None] = mapped_column(String(200))              # templated: ids and tokens replaced
    message: Mapped[str] = mapped_column(String(500))
    stack: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String(40), index=True)
    app_version: Mapped[str | None] = mapped_column(String(32))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_role: Mapped[str | None] = mapped_column(String(16))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)


class RecoveryEvent(Base):
    __tablename__ = "recovery_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)   # ai_fallback | retry | frontend_recovery | restart ...
    component: Mapped[str] = mapped_column(String(32), index=True)
    outcome: Mapped[str] = mapped_column(String(16), index=True)  # recovered | failed | gave_up
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    detail: Mapped[str | None] = mapped_column(String(500))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))


class HealthSample(Base):
    __tablename__ = "health_samples"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    component: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16))     # operational | degraded | unavailable | not_configured | unknown
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(String(500))
    trigger: Mapped[str] = mapped_column(String(16), default="scheduled")   # scheduled | manual


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (UniqueConstraint("requester_id", "client_token", name="uq_ticket_client_token"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    requester_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    requester_role: Mapped[str | None] = mapped_column(String(16), index=True)
    guest_name: Mapped[str | None] = mapped_column(String(120))        # sign-in page requests (no account session)
    guest_contact: Mapped[str | None] = mapped_column(String(160))
    subject: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(32), index=True)
    module: Mapped[str] = mapped_column(String(32), index=True)
    priority: Mapped[str] = mapped_column(String(16), default="normal", index=True)   # low|normal|high|critical
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    team: Mapped[str] = mapped_column(String(16), default="admin", index=True)   # admin | trainer | technical | ai
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    routing_reason: Mapped[str | None] = mapped_column(String(300))
    related_assessment_id: Mapped[int | None] = mapped_column(ForeignKey("assessments.id", ondelete="SET NULL"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    diagnostics: Mapped[dict | None] = mapped_column(JSON)              # sanitized
    source: Mapped[str] = mapped_column(String(16), default="app")      # app | assistant | login | automatic
    client_token: Mapped[str | None] = mapped_column(String(64))       # idempotency: one ticket per submit
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    rating: Mapped[int | None] = mapped_column(Integer)
    rating_comment: Mapped[str | None] = mapped_column(String(1000))
    resolution_confirmed: Mapped[bool | None] = mapped_column(Boolean)

    requester: Mapped[User | None] = relationship(foreign_keys=[requester_id])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    incident: Mapped[Incident | None] = relationship()
    messages: Mapped[list["TicketMessage"]] = relationship(back_populates="ticket", cascade="all, delete-orphan",
                                                           order_by="TicketMessage.id")
    attachments: Mapped[list["TicketAttachment"]] = relationship(back_populates="ticket",
                                                                 cascade="all, delete-orphan",
                                                                 order_by="TicketAttachment.id")


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    author_role: Mapped[str | None] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16), default="message")   # message | status | system
    internal: Mapped[bool] = mapped_column(Boolean, default=False)       # private note: support staff only
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    ticket: Mapped[SupportTicket] = relationship(back_populates="messages")
    author: Mapped[User | None] = relationship()


class TicketAttachment(Base):
    __tablename__ = "ticket_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("ticket_messages.id", ondelete="SET NULL"))
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    path: Mapped[str] = mapped_column(String(255))           # private storage, never under /uploads
    filename: Mapped[str] = mapped_column(String(160))
    size: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    ticket: Mapped[SupportTicket] = relationship(back_populates="attachments")


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(String(500))
    link: Mapped[str | None] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    user_role: Mapped[str | None] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16), index=True)        # feedback | feature
    module: Mapped[str] = mapped_column(String(32), default="general")
    rating: Mapped[int | None] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="new")   # new | reviewed | planned | done | declined
    admin_note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    user: Mapped[User | None] = relationship()


class IdSequence(Base):
    """Next number for generated IDs per prefix (AISEMP1001, AISEMP1002 ...). Advanced with a compare-and-swap
    UPDATE, so two approvals running at the same time can never receive the same number."""
    __tablename__ = "id_sequences"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AccountActivation(Base):
    """Single-use, expiring link that lets a new user choose their own password. Only a SHA-256 hash of the token
    is stored: the token itself exists only in the link that was delivered."""
    __tablename__ = "account_activations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class CredentialDelivery(Base):
    """One attempt to deliver sign-in details and the ID card to a person (e-mail or a manual WhatsApp share).
    status: pending | sending | sent | failed | shared (WhatsApp opened by an administrator) | cancelled.
    open_key is set while the delivery is pending/sending, so the same person and channel cannot be queued twice."""
    __tablename__ = "credential_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    submission_id: Mapped[int | None] = mapped_column(ForeignKey("form_submissions.id", ondelete="SET NULL"),
                                                      index=True)
    channel: Mapped[str] = mapped_column(String(16))                  # email | whatsapp
    kind: Mapped[str] = mapped_column(String(16), default="manual")   # auto | manual | resend | bulk | retry
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    recipient: Mapped[str | None] = mapped_column(String(160))         # e-mail address or phone (admins only)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))         # sanitised: never a token or a secret
    provider: Mapped[str | None] = mapped_column(String(24))
    provider_ref: Mapped[str | None] = mapped_column(String(120))
    open_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    activation_id: Mapped[int | None] = mapped_column(ForeignKey("account_activations.id", ondelete="SET NULL"))
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    requester: Mapped[User | None] = relationship(foreign_keys=[requested_by])
