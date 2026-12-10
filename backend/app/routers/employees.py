from __future__ import annotations

import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Employee, PhotoRequest, User, new_token
from ..services import photos
from ..services.company import is_personal_email, public_email
from ..security import get_current_user, require_admin
from ..services.uploads import delete_upload, upload_url
from ..utils import audit, iso_utc, qr_url
from ..services.accounts import (
    create_account, link_account_to_employee, normalize_email, normalize_username,
)

router = APIRouter(prefix="/api/employees", tags=["Employees"])
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _email(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    if not EMAIL_RE.match(v):
        raise ValueError("Enter a valid email address.")
    return v.lower()


def _blood(v: str | None) -> str | None:
    from ..services.employee_import import parse_blood_group
    return parse_blood_group(v) if v not in (None, "") else None


def _joined(v: date | None) -> date | None:
    if v is not None and (v.year < 1950 or v > date.today() + timedelta(days=366)):
        raise ValueError("Date of joining is out of range.")
    return v


class EmployeeBase(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    designation: str = Field(..., min_length=2, max_length=120)
    department: str = Field(..., min_length=2, max_length=80)
    branch: str | None = Field(None, max_length=120)
    work_email: str | None = Field(None, max_length=160)
    work_phone: str | None = Field(None, max_length=40)
    personal_phone: str | None = Field(None, max_length=40)
    show_email_public: bool = True
    personal_email_public: bool = False      # approve a personal mailbox (gmail.com, ...) for the public profile
    show_phone_public: bool = False
    show_photo_public: bool = True
    joined_on: date | None = None
    blood_group: str | None = Field(None, max_length=40)

    @field_validator("work_email")
    @classmethod
    def _v_email(cls, v):
        return _email(v)

    @field_validator("blood_group")
    @classmethod
    def _v_blood(cls, v):
        return _blood(v)

    @field_validator("joined_on")
    @classmethod
    def _v_joined(cls, v):
        return _joined(v)


class EmployeeCreate(EmployeeBase):
    employee_code: str | None = Field(None, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    create_account: bool = False
    username: str | None = None
    password: str | None = None


class EmployeeUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=120)
    designation: str | None = Field(None, min_length=2, max_length=120)
    department: str | None = Field(None, min_length=2, max_length=80)
    branch: str | None = Field(None, max_length=120)
    work_email: str | None = Field(None, max_length=160)
    work_phone: str | None = Field(None, max_length=40)
    personal_phone: str | None = Field(None, max_length=40)
    show_email_public: bool | None = None
    personal_email_public: bool | None = None
    show_phone_public: bool | None = None
    show_photo_public: bool | None = None
    joined_on: date | None = None
    blood_group: str | None = Field(None, max_length=40)
    employee_code: str | None = Field(None, max_length=32, pattern=r"^[A-Za-z0-9-]+$")

    @field_validator("work_email")
    @classmethod
    def _v_email(cls, v):
        return _email(v)

    @field_validator("blood_group")
    @classmethod
    def _v_blood(cls, v):
        return _blood(v)

    @field_validator("joined_on")
    @classmethod
    def _v_joined(cls, v):
        return _joined(v)


def employee_out(e: Employee, request: Request | None = None, *, confidential: bool = True) -> dict:
    out = {
        "id": e.id, "employee_code": e.employee_code, "full_name": e.full_name, "designation": e.designation,
        "department": e.department, "branch": e.branch, "work_email": e.work_email, "work_phone": e.work_phone,
        "show_email_public": e.show_email_public, "show_phone_public": e.show_phone_public,
        "show_photo_public": e.show_photo_public, "personal_email_public": bool(e.personal_email_public),
        "email_is_personal": is_personal_email(e.work_email), "public_email": public_email(e),
        "photo_url": upload_url(e.photo_path), "is_active": e.is_active,
        "joined_on": e.joined_on.isoformat() if e.joined_on else None,
        "qr_token": e.qr_token, "qr_url": qr_url("e", e.qr_token, request),
        "qr_image": f"/api/public/qr/e/{e.qr_token}.png",
        "user_id": e.user_id, "username": e.user.username if e.user else None,
        "created_at": iso_utc(e.created_at), "updated_at": iso_utc(e.updated_at),
    }
    if confidential:
        out["personal_phone"] = e.personal_phone
        out["blood_group"] = e.blood_group           # administrators and the employee only; never public
    return out


def _get(db: Session, employee_id: int) -> Employee:
    e = db.get(Employee, employee_id)
    if not e:
        raise HTTPException(404, "Employee not found.")
    return e


def next_employee_code(db: Session) -> str:
    """Next employee ID in the configured format (AISEMP1001 ...); concurrency-safe, see services/idgen.py."""
    from ..services import idgen
    return idgen.allocate(db, "employee", check_username=False)


@router.get("", summary="List and filter employees")
def list_employees(request: Request, q: str | None = None, department: str | None = None,
                   status: str | None = None, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(Employee).order_by(Employee.full_name)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Employee.full_name).like(like), func.lower(Employee.employee_code).like(like),
                              func.lower(Employee.designation).like(like), func.lower(Employee.work_email).like(like)))
    if department:
        stmt = stmt.where(Employee.department == department)
    if status in ("active", "inactive"):
        stmt = stmt.where(Employee.is_active.is_(status == "active"))
    return [employee_out(e, request) for e in db.scalars(stmt)]


@router.get("/departments", summary="Distinct departments")
def departments(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return sorted(set(db.scalars(select(Employee.department))))


@router.get("/me", summary="Employee record of the signed-in user")
def my_employee(request: Request, user: User = Depends(get_current_user)):
    if not user.employee:
        raise HTTPException(404, "No employee record is linked to your account.")
    return employee_out(user.employee, request)


def _my_employee(user: User) -> Employee:
    if not user.employee:
        raise HTTPException(404, "No employee record is linked to your account.")
    return user.employee


def _my_request_out(db: Session, e: Employee) -> dict:
    r = db.scalar(select(PhotoRequest).where(PhotoRequest.employee_id == e.id).order_by(PhotoRequest.id.desc()))
    return {"request": None if not r else {"id": r.id, "status": r.status, "note": r.note,
                                           "created_at": iso_utc(r.created_at), "reviewed_at": iso_utc(r.reviewed_at)},
            "photo_url": upload_url(e.photo_path)}


@router.get("/me/photo-request", summary="My latest profile photo update request")
def my_photo_request(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _my_request_out(db, _my_employee(user))


@router.get("/me/photo-request/photo", summary="The photo in my pending request")
def my_photo_request_photo(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    e = _my_employee(user)
    r = db.scalar(select(PhotoRequest).where(PhotoRequest.employee_id == e.id, PhotoRequest.status == "pending"))
    if not r or not r.photo_path:
        raise HTTPException(404, "No pending photo.")
    return Response(photos.read_private(r.photo_path), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store"})


@router.post("/me/photo-request", status_code=201,
             summary="Ask an administrator to change my profile photo (my QR code and ID stay the same)")
async def request_photo(request: Request, file: UploadFile = File(...), user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    e = _my_employee(user)
    rel = photos.save_private(await file.read(photos.MAX_BYTES + 1), "requests")
    old = []
    for r in db.scalars(select(PhotoRequest).where(PhotoRequest.employee_id == e.id,
                                                   PhotoRequest.status == "pending")):
        old.append(r.photo_path)
        r.status, r.photo_path = "cancelled", None        # one pending request at a time: the newest wins
    db.add(PhotoRequest(employee_id=e.id, requested_by=user.id, photo_path=rel))
    audit(db, user, "employee.photo_requested", f"{e.employee_code} requested a new profile photo",
          entity_type="employee", entity_id=e.id, request=request)
    db.commit()
    for o in old:
        photos.delete(o, private=True)
    return _my_request_out(db, e)


@router.delete("/me/photo-request", summary="Cancel my pending photo request")
def cancel_photo_request(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    e = _my_employee(user)
    r = db.scalar(select(PhotoRequest).where(PhotoRequest.employee_id == e.id, PhotoRequest.status == "pending"))
    if not r:
        raise HTTPException(404, "There is no pending request.")
    old, r.status, r.photo_path = r.photo_path, "cancelled", None
    db.commit()
    photos.delete(old, private=True)
    return _my_request_out(db, e)


@router.get("/{employee_id}", summary="Employee details")
def get_employee(employee_id: int, request: Request, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    if user.role != "admin" and e.user_id != user.id:
        raise HTTPException(403, "You can only view your own employee record.")
    return employee_out(e, request)


@router.post("", status_code=201, summary="Create employee (optionally with a login account)")
def create_employee(body: EmployeeCreate, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    code = (body.employee_code or next_employee_code(db)).upper()
    if db.scalar(select(Employee).where(Employee.employee_code == code)):
        raise HTTPException(409, f"Employee ID {code} already exists.")
    user = None
    if body.create_account:
        if not body.username or not body.password:
            raise HTTPException(422, "Username and password are required to create a login account.")
        try:
            username = normalize_username(body.username)
        except ValueError as exc:
            raise HTTPException(422, {"reason": "invalid_username", "field": "username", "message": str(exc)})
        user = create_account(db, username=username, full_name=body.full_name.strip(), email=body.work_email,
                              role="employee", password=body.password)
    data = body.model_dump(exclude={"employee_code", "create_account", "username", "password"})
    e = Employee(employee_code=code, user_id=user.id if user else None, **data)
    db.add(e)
    db.flush()
    audit(db, admin, "employee.created", f"Added employee {e.full_name} ({code})", entity_type="employee",
          entity_id=e.id, request=request)
    db.commit()
    db.refresh(e)
    return employee_out(e, request)


@router.patch("/{employee_id}", summary="Update employee")
def update_employee(employee_id: int, body: EmployeeUpdate, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    changes = body.model_dump(exclude_unset=True)
    if "employee_code" in changes and changes["employee_code"]:
        changes["employee_code"] = changes["employee_code"].upper()
        clash = db.scalar(select(Employee).where(Employee.employee_code == changes["employee_code"],
                                                 Employee.id != e.id))
        if clash:
            raise HTTPException(409, "That employee ID is already in use.")
    for k, v in changes.items():
        setattr(e, k, v)
    if e.user and "full_name" in changes:
        e.user.full_name = e.full_name
    audit(db, admin, "employee.updated", f"Updated employee {e.full_name}", entity_type="employee", entity_id=e.id,
          details={k: ("(changed)" if k in ("personal_phone", "blood_group") else str(v))
                   for k, v in changes.items()}, request=request)
    db.commit()
    return employee_out(e, request)


@router.post("/{employee_id}/status", summary="Activate or deactivate employee")
def set_status(employee_id: int, active: bool, request: Request, admin: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    if e.user_id == admin.id and not active:
        raise HTTPException(400, "You cannot deactivate your own account.")
    e.is_active = active
    if e.user:
        e.user.is_active = active
    audit(db, admin, "employee.activated" if active else "employee.deactivated",
          f"{'Reactivated' if active else 'Deactivated'} employee {e.full_name}", entity_type="employee",
          entity_id=e.id, request=request)
    db.commit()
    return employee_out(e, request)


class AccountIn(BaseModel):
    username: str
    password: str = Field(..., min_length=8, max_length=128)
    email: str | None = None  # defaults to the employee's work e-mail

    @field_validator("username")
    @classmethod
    def _u(cls, v):
        return normalize_username(v)

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        return normalize_email(v)


@router.post("/{employee_id}/account", status_code=201,
             summary="Create and link a login account for an existing employee (admin)")
def create_login_account(employee_id: int, body: AccountIn, request: Request, admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    email = body.email if "email" in body.model_fields_set else e.work_email
    u = link_account_to_employee(db, e, username=body.username, password=body.password, email=email)
    audit(db, admin, "employee.account_created",
          f"Created login '{u.username}' for existing employee {e.full_name} ({e.employee_code})",
          entity_type="employee", entity_id=e.id, details={"user_id": u.id, "username": u.username}, request=request)
    db.commit()
    db.refresh(e)
    return employee_out(e, request)


@router.post("/{employee_id}/photo", summary="Upload profile photo")
async def upload_photo(employee_id: int, request: Request, file: UploadFile = File(...),
                       admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    path = photos.save(photos.clean(await file.read(photos.MAX_BYTES + 1)), "employees", private=False)
    delete_upload(e.photo_path)
    e.photo_path = path
    audit(db, admin, "employee.photo", f"Updated photo for {e.full_name}", entity_type="employee", entity_id=e.id,
          request=request)
    db.commit()
    return employee_out(e, request)


@router.delete("/{employee_id}/photo", summary="Remove the profile photo (initials are shown instead)")
def remove_photo(employee_id: int, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    old, e.photo_path = e.photo_path, None
    if old:
        audit(db, admin, "employee.photo_removed", f"Removed the photo of {e.full_name}", entity_type="employee",
              entity_id=e.id, request=request)
    db.commit()
    delete_upload(old)
    return employee_out(e, request)


@router.post("/{employee_id}/regenerate-qr", summary="Issue a new QR token (invalidates printed ID cards)")
def regenerate_qr(employee_id: int, request: Request, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    e = _get(db, employee_id)
    e.qr_token = new_token()
    audit(db, admin, "employee.qr_regenerated", f"Re-issued QR for {e.full_name} (old card revoked)",
          entity_type="employee", entity_id=e.id, request=request)
    db.commit()
    return employee_out(e, request)
