"""Account rules shared by admin user management and employee onboarding (accounts are admin-created only)."""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Employee, User
from ..security import hash_password, validate_password_strength

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def conflict(field: str, message: str) -> HTTPException:
    return HTTPException(409, {"reason": f"duplicate_{field}", "field": field, "message": message})


def invalid(field: str, message: str) -> HTTPException:
    return HTTPException(422, {"reason": f"invalid_{field}", "field": field, "message": message})


def normalize_username(v: str) -> str:
    v = (v or "").strip().lower()
    if not USERNAME_RE.match(v):
        raise ValueError("Username must be 3-64 characters, start with a letter or number and use only "
                         "letters, numbers, dot, dash or underscore.")
    return v


def normalize_email(v: str | None, *, required: bool = False) -> str | None:
    v = (v or "").strip().lower()
    if not v:
        if required:
            raise ValueError("E-mail is required.")
        return None
    if len(v) > 160 or not EMAIL_RE.match(v):
        raise ValueError("Enter a valid e-mail address.")
    return v


def normalize_name(v: str) -> str:
    v = re.sub(r"\s+", " ", (v or "").strip())
    if len(v) < 2 or len(v) > 120:
        raise ValueError("Full name must be 2-120 characters.")
    if re.search(r"[<>{}\\]|https?://", v):
        raise ValueError("Full name contains characters that are not allowed.")
    return v


def assert_available(db: Session, username: str, email: str | None, *, exclude_id: int | None = None) -> None:
    stmt = select(User.id).where(func.lower(User.username) == username.lower())
    if exclude_id:
        stmt = stmt.where(User.id != exclude_id)
    if db.scalar(stmt):
        raise conflict("username", f"The username '{username}' is already taken.")
    if email:
        stmt = select(User.id).where(func.lower(User.email) == email.lower())
        if exclude_id:
            stmt = stmt.where(User.id != exclude_id)
        if db.scalar(stmt):
            raise conflict("email", "An account with this e-mail address already exists.")


def next_employee_code(db: Session) -> str:
    codes = db.scalars(select(Employee.employee_code).where(Employee.employee_code.like("EMP-%"))).all()
    nums = [int(c[4:]) for c in codes if c[4:].isdigit()]
    return f"EMP-{(max(nums) + 1) if nums else 1001:04d}"


def create_account(db: Session, *, username: str, full_name: str, email: str | None, role: str,
                   password: str) -> User:
    """Validate and insert a user. Raises 409 for duplicates and 422 for weak passwords. Caller commits."""
    validate_password_strength(password, username, email)
    assert_available(db, username, email)
    u = User(username=username, full_name=full_name, email=email, role=role,
             password_hash=hash_password(password))
    db.add(u)
    db.flush()
    return u


def ensure_employee_record(db: Session, user: User, *, designation: str | None = None,
                           department: str | None = None, employee_code: str | None = None,
                           work_phone: str | None = None) -> Employee:
    """Link an employee record (with a fresh, unique QR token) to an employee account if it has none."""
    if user.employee:
        return user.employee
    code = (employee_code or next_employee_code(db)).upper()
    if db.scalar(select(Employee.id).where(Employee.employee_code == code)):
        raise conflict("employee_code", f"Employee ID {code} already exists.")
    e = Employee(employee_code=code, user_id=user.id, full_name=user.full_name,
                 designation=(designation or "Employee").strip(), department=(department or "General").strip(),
                 work_email=user.email, work_phone=work_phone or None)
    db.add(e)
    db.flush()
    db.refresh(user)
    return e


def link_account_to_employee(db: Session, employee: Employee, *, username: str, password: str,
                             email: str | None = None) -> User:
    """Create a login for an existing employee record and link it in place.

    The employee row is only given a user_id: its ID, QR token, profile and attendance history are untouched
    (attendance is keyed to the employee record, not the login). Caller commits.
    """
    if employee.user_id:
        linked = db.get(User, employee.user_id)
        raise HTTPException(409, {"reason": "already_linked", "field": "employee_id",
                                  "message": f"{employee.full_name} already has a login account"
                                             f"{f' ({linked.username})' if linked else ''}."})
    u = create_account(db, username=username, full_name=employee.full_name, email=email, role="employee",
                       password=password)
    u.is_active = employee.is_active  # an inactive employee gets a disabled login until reactivated
    employee.user_id = u.id
    db.flush()
    db.refresh(u)
    return u
