"""Sequential, collision-free IDs such as AISEMP1001, AISEMP1002 ... (prefix and start are configurable).

Concurrency: the next number lives in `id_sequences` and is taken with a compare-and-swap UPDATE
(`... SET next_value = n + 1 WHERE key = :k AND next_value = n`). Only one transaction can move the counter from n, so
two approvals running at the same moment (even in different server processes) never receive the same number. On top
of that every candidate is checked against existing codes and usernames, and the database's unique constraints on
employee_code / student_code / username are the final guard.

Existing records are never renumbered: the counter starts above the highest number already used with that prefix.
"""
from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Employee, IdSequence, StudentProfile, User
from . import onboarding_settings as ons

MAX_TRIES = 500


def fmt_for(db: Session, audience: str) -> dict:
    return ons.get(db)["id_formats"][audience]


def format_code(prefix: str, n: int, digits: int) -> str:
    return f"{prefix}{n:0{digits}d}"


def _highest_used(db: Session, prefix: str) -> int:
    best = 0
    for model, col in ((Employee, Employee.employee_code), (StudentProfile, StudentProfile.student_code)):
        for code in db.scalars(select(col).where(func.upper(col).like(prefix.replace("%", "") + "%"))):
            rest = code.upper()[len(prefix):]
            if rest.isdigit():
                best = max(best, int(rest))
    return best


def _taken(db: Session, code: str, check_username: bool) -> bool:
    c = code.upper()
    if db.scalar(select(Employee.id).where(func.upper(Employee.employee_code) == c)):
        return True
    if db.scalar(select(StudentProfile.id).where(func.upper(StudentProfile.student_code) == c)):
        return True
    return bool(check_username and db.scalar(select(User.id).where(func.lower(User.username) == code.lower())))


def _ensure_row(db: Session, key: str, start: int) -> None:
    if db.get(IdSequence, key) is not None:
        return
    first = max(start, _highest_used(db, key) + 1)
    try:
        with db.begin_nested():
            db.add(IdSequence(key=key, next_value=first))
    except IntegrityError:          # another request created it first: use theirs
        pass


def allocate(db: Session, audience: str, *, check_username: bool = True, reserved: set[str] | None = None) -> str:
    """Reserve and return the next free ID for this audience ('employee' | 'student')."""
    fmt = fmt_for(db, audience)
    prefix, digits = fmt["prefix"], int(fmt["digits"])
    _ensure_row(db, prefix, int(fmt["start"]))
    reserved = reserved if reserved is not None else set()
    for _ in range(MAX_TRIES):
        n = db.scalar(select(IdSequence.next_value).where(IdSequence.key == prefix)
                      .execution_options(populate_existing=True))
        if n < int(fmt["start"]):                       # the start number was raised in the settings
            n2 = int(fmt["start"])
        else:
            n2 = n
        res = db.execute(update(IdSequence).where(IdSequence.key == prefix, IdSequence.next_value == n)
                         .values(next_value=n2 + 1).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            continue                                    # someone else took n; read again
        code = format_code(prefix, n2, digits)
        if code.upper() in reserved or _taken(db, code, check_username):
            continue                                    # already used (e.g. entered by hand): skip it
        reserved.add(code.upper())
        return code
    raise RuntimeError("Could not allocate a free ID - check the ID prefix settings.")


def preview(db: Session, audience: str) -> str:
    """The ID the next approval would most likely receive (nothing is reserved)."""
    fmt = fmt_for(db, audience)
    row = db.get(IdSequence, fmt["prefix"])
    n = max(int(fmt["start"]), row.next_value if row else _highest_used(db, fmt["prefix"]) + 1)
    for _ in range(MAX_TRIES):
        code = format_code(fmt["prefix"], n, int(fmt["digits"]))
        if not _taken(db, code, True):
            return code
        n += 1
    return format_code(fmt["prefix"], n, int(fmt["digits"]))
