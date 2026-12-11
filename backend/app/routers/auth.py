from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..security import (
    LoginThrottle, create_access_token, get_current_user, hash_password, login_throttle, needs_rehash,
    validate_password_strength, verify_password,
)
from ..services import activation
from ..services.uploads import upload_url
from ..utils import audit, iso_utc, now_utc, qr_url

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


def user_out(u: User, request: Request | None = None) -> dict:
    e = u.employee
    return {
        "id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "role": u.role,
        "is_active": u.is_active, "must_change_password": bool(u.must_change_password),
        "last_login_at": iso_utc(u.last_login_at), "created_at": iso_utc(u.created_at),
        "employee": {
            "id": e.id, "employee_code": e.employee_code, "designation": e.designation,
            "department": e.department, "photo_url": upload_url(e.photo_path), "qr_token": e.qr_token,
            "qr_image": f"/api/public/qr/e/{e.qr_token}.png", "qr_url": qr_url("e", e.qr_token, request),
            "is_active": e.is_active,
        } if e else None,
    }


@router.post("/login", summary="Sign in and receive a JWT access token")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    username = body.username.strip()
    login_throttle.check(request, username)
    user = db.scalar(select(User).where(func.lower(User.username) == username.lower()))
    if user is None and username.lower() == "student":
        # Backward compatibility: the demo account 'student' was renamed to 'intern' (same account and password).
        user = db.scalar(select(User).where(User.username == "intern", User.role == "intern"))
    if not user or not verify_password(body.password, user.password_hash):
        login_throttle.fail(request, username)
        raise HTTPException(401, "Invalid username or password.")
    if not user.is_active:
        raise HTTPException(403, "This account has been deactivated. Contact your administrator.")
    if user.must_change_password and user.temp_password_expires_at and now_utc() > user.temp_password_expires_at:
        raise HTTPException(403, {"reason": "temporary_password_expired",
                                  "message": "Your temporary password has expired. Ask your administrator to "
                                             "issue a new one."})
    login_throttle.reset(request, username)
    if needs_rehash(user.password_hash):  # upgrade legacy PBKDF2 hashes to bcrypt
        user.password_hash = hash_password(body.password)
    user.last_login_at = now_utc()
    audit(db, user, "auth.login", f"{user.full_name} signed in", entity_type="user", entity_id=user.id,
          request=request)
    db.commit()
    from ..services.room_tickets import is_operator
    return {"access_token": create_access_token(user), "token_type": "bearer",
            "user": {**user_out(user), "room_operator": is_operator(db, user)}}


@router.get("/me", summary="Current user profile")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..services.room_tickets import is_operator
    return {**user_out(user), "room_operator": is_operator(db, user)}


@router.post("/change-password", summary="Change own password")
def change_password(body: ChangePasswordIn, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, {"reason": "wrong_password", "field": "current_password",
                                  "message": "Current password is incorrect."})
    if body.new_password == body.current_password:
        raise HTTPException(422, {"reason": "same_password", "field": "new_password",
                                  "message": "Choose a password different from your current one."})
    validate_password_strength(body.new_password, user.username, user.email)
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.temp_password_expires_at = None
    # Invalidate every other session; this response carries a fresh token for the current one.
    user.password_changed_at = now_utc()
    audit(db, user, "auth.password_changed", f"{user.full_name} changed their password", entity_type="user",
          entity_id=user.id, request=request)
    db.commit()
    return {"ok": True, "access_token": create_access_token(user), "token_type": "bearer"}


# --------------------------------------------------------------------------- account activation (public)
# The token travels in the JSON body (never in a URL), so it does not appear in access logs.
activation_throttle = LoginThrottle(limit=20, window=600)


class ActivationCheckIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


class ActivateIn(ActivationCheckIn):
    password: str = Field(..., min_length=8, max_length=128)


def _activation_guard(request: Request) -> None:
    activation_throttle.check(request, "activation")


@router.post("/activation/check", summary="Validate an activation link (shows whose account it is)")
def activation_check(body: ActivationCheckIn, request: Request, db: Session = Depends(get_db)):
    _activation_guard(request)
    try:
        row = activation.check(db, body.token)
    except HTTPException:
        activation_throttle.fail(request, "activation")
        raise
    u = row.user
    code = u.employee.employee_code if u.employee else None
    if code is None:
        from ..models import InternProfile
        p = db.scalar(select(InternProfile).where(InternProfile.user_id == u.id))
        code = p.intern_code if p else None
    return {"full_name": u.full_name, "username": u.username, "code": code, "expires_at": iso_utc(row.expires_at)}


@router.post("/activate", summary="Activate an account: choose a password with a single-use link")
def activate(body: ActivateIn, request: Request, db: Session = Depends(get_db)):
    _activation_guard(request)
    try:
        user = activation.activate(db, body.token, body.password)
    except HTTPException as exc:
        if exc.status_code in (404, 410):
            activation_throttle.fail(request, "activation")
        db.rollback()
        raise
    audit(db, user, "auth.account_activated", f"{user.full_name} activated their account", entity_type="user",
          entity_id=user.id, request=request)
    db.commit()
    return {"ok": True, "username": user.username,
            "message": "Your account is active. Sign in with your username and new password."}
