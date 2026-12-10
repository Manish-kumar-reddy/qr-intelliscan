"""Account management. Accounts are created by administrators only — there is no public sign-up."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, BeforeValidator, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Employee, User
from ..security import hash_password, require_admin, require_staff_trainer, validate_password_strength
from ..services.accounts import (
    assert_available, create_account, ensure_employee_record, link_account_to_employee, normalize_email,
    normalize_name, normalize_username,
)
from ..utils import audit, legacy_term, now_utc
from .auth import user_out

router = APIRouter(prefix="/api/users", tags=["Users"])
Role = Annotated[Literal["admin", "employee", "trainer", "intern", "tech_support"], BeforeValidator(legacy_term)]


class UserCreate(BaseModel):
    username: str
    full_name: str
    email: str | None = None
    role: Role
    password: str = Field(..., min_length=8, max_length=128)
    # Used only when role == "employee". Either link an existing employee record that has no login (employee_id),
    # or create a new employee record with a unique ID and QR code from the fields below.
    employee_id: int | None = None
    designation: str | None = Field(None, max_length=120)
    department: str | None = Field(None, max_length=80)
    employee_code: str | None = Field(None, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    work_phone: str | None = Field(None, max_length=40)

    @field_validator("username")
    @classmethod
    def _u(cls, v):
        return normalize_username(v)

    @field_validator("full_name")
    @classmethod
    def _n(cls, v):
        return normalize_name(v)

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        return normalize_email(v)


class UserUpdate(BaseModel):
    username: str | None = None
    full_name: str | None = None
    email: str | None = None
    role: Role | None = None
    is_active: bool | None = None

    @field_validator("username")
    @classmethod
    def _u(cls, v):
        return None if v is None else normalize_username(v)

    @field_validator("full_name")
    @classmethod
    def _n(cls, v):
        return None if v is None else normalize_name(v)

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        return normalize_email(v)


class ResetPassword(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True)))


def _get(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found.")
    return u


@router.get("", summary="List users (admin); trainers may list interns")
def list_users(role: str | None = None, q: str | None = Query(None, max_length=80),
               user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    if user.role == "trainer" and role != "intern":
        raise HTTPException(403, "Trainers can only list interns.")
    stmt = select(User).options(selectinload(User.employee)).order_by(User.full_name)
    if role:
        stmt = stmt.where(User.role == role)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(User.full_name).like(like), func.lower(User.username).like(like),
                              func.lower(User.email).like(like)))
    return [user_out(u) for u in db.scalars(stmt)]


def create_user_record(db: Session, body: UserCreate) -> User:
    """Create an account; employee accounts automatically get an employee record with a unique ID and QR."""
    if body.employee_id is not None:
        if body.role != "employee":
            raise HTTPException(422, "Only employee accounts can be linked to an employee record.")
        e = db.get(Employee, body.employee_id)
        if not e:
            raise HTTPException(404, "Employee not found.")
        return link_account_to_employee(db, e, username=body.username, password=body.password,
                                        email=body.email or e.work_email)
    u = create_account(db, username=body.username, full_name=body.full_name, email=body.email, role=body.role,
                       password=body.password)
    if body.role == "employee":
        ensure_employee_record(db, u, designation=body.designation, department=body.department,
                               employee_code=body.employee_code, work_phone=body.work_phone)
    return u


@router.post("", status_code=201, summary="Create a user account (admin)")
def create_user(body: UserCreate, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    u = create_user_record(db, body)
    extra = (f" linked to existing employee {u.employee.employee_code}" if body.employee_id
             else f" with employee ID {u.employee.employee_code}" if u.employee else "")
    audit(db, admin, "user.created", f"Created {u.role} account '{u.username}'{extra}", entity_type="user",
          entity_id=u.id, request=request)
    db.commit()
    db.refresh(u)
    return user_out(u, request)


@router.patch("/{user_id}", summary="Edit account details, role or status (admin)")
def update_user(user_id: int, body: UserUpdate, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    u = _get(db, user_id)
    changes = body.model_dump(exclude_unset=True)
    if u.id == admin.id and (changes.get("is_active") is False or changes.get("role", "admin") != "admin"):
        raise HTTPException(400, "You cannot deactivate or demote your own account.")
    removes_admin = u.role == "admin" and u.is_active and (
        changes.get("is_active") is False or changes.get("role", "admin") != "admin")
    if removes_admin and _active_admins(db) <= 1:
        raise HTTPException(400, "At least one active administrator account must remain.")
    if "username" in changes and changes["username"] is None:
        changes.pop("username")
    if "full_name" in changes and changes["full_name"] is None:
        changes.pop("full_name")
    assert_available(db, changes.get("username", u.username),
                     changes["email"] if "email" in changes else None, exclude_id=u.id)
    for k, v in changes.items():
        setattr(u, k, v)
    if u.employee and "full_name" in changes:
        u.employee.full_name = u.full_name
    created_emp = None
    if u.role == "employee" and not u.employee:
        created_emp = ensure_employee_record(db, u)
    audit(db, admin, "user.updated", f"Updated account '{u.username}'"
          + (f"; created employee ID {created_emp.employee_code}" if created_emp else ""),
          entity_type="user", entity_id=u.id, details=changes, request=request)
    db.commit()
    db.refresh(u)
    return user_out(u, request)


@router.post("/{user_id}/reset-password", summary="Set a new password for a user (admin)")
def reset_password(user_id: int, body: ResetPassword, request: Request, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    u = _get(db, user_id)
    validate_password_strength(body.new_password, u.username, u.email)
    u.password_hash = hash_password(body.new_password)
    u.password_changed_at = now_utc()  # signs the user out of existing sessions
    audit(db, admin, "user.password_reset", f"Reset password for '{u.username}'", entity_type="user",
          entity_id=u.id, request=request)
    db.commit()
    return {"ok": True}
