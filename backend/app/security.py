"""Password hashing, JWT handling and role-based dependencies."""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_db
from .models import User

ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, stored: str) -> bool:
    """Verify bcrypt hashes and legacy PBKDF2 hashes imported from the prototype."""
    if stored.startswith("pbkdf2_sha256$"):
        _, iterations, salt, digest = stored.split("$", 3)
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations)).hex()
        return hmac.compare_digest(calc, digest)
    try:
        return bcrypt.checkpw(password.encode()[:72], stored.encode())
    except ValueError:
        return False


def needs_rehash(stored: str) -> bool:
    return not stored.startswith("$2")


COMMON_PASSWORDS = {
    "password", "password1", "password123", "passw0rd", "12345678", "123456789", "1234567890", "qwerty123",
    "qwertyuiop", "iloveyou1", "welcome1", "welcome123", "admin123", "admin1234", "letmein1", "abc12345",
    "abcd1234", "11111111", "00000000", "changeme1", "intern1", "intern123", "trainer1", "employee1",
}


def password_problems(password: str, username: str | None = None, email: str | None = None) -> list[str]:
    """Return human-readable reasons a password is too weak (empty list = acceptable)."""
    problems = []
    if len(password) < 8:
        problems.append("be at least 8 characters long")
    if len(password) > 128:
        problems.append("be at most 128 characters long")
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        problems.append("contain both letters and numbers")
    if password != password.strip():
        problems.append("not start or end with a space")
    low = password.lower()
    if low in COMMON_PASSWORDS:
        problems.append("not be a commonly used password")
    if username and len(username) >= 3 and username.lower() in low:
        problems.append("not contain your username")
    if email and "@" in email and len(email.split("@")[0]) >= 3 and email.split("@")[0].lower() in low:
        problems.append("not contain your e-mail name")
    return problems


def validate_password_strength(password: str, username: str | None = None, email: str | None = None) -> None:
    problems = password_problems(password, username, email)
    if problems:
        raise HTTPException(422, {"reason": "weak_password", "field": "password",
                                  "message": "Password must " + ", ".join(problems) + "."})


# --------------------------------------------------------------------------- JWT
def _password_version(user: User) -> str | None:
    return user.password_changed_at.isoformat() if user.password_changed_at else None


def create_access_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(hours=s.jwt_expire_hours),
        # Password version: any password change/reset makes every earlier token invalid, regardless of timing.
        "pv": _password_version(user),
        "iss": "qr-intelliscan",
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def _decode(token: str) -> dict:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM], issuer="qr-intelliscan")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has expired. Please sign in again.")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid authentication token.")


# While an account still has its temporary password, only these endpoints are usable.
PASSWORD_CHANGE_PATHS = ("/api/auth/me", "/api/auth/change-password")


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required.",
                            headers={"WWW-Authenticate": "Bearer"})
    payload = _decode(creds.credentials)
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found or deactivated.")
    if payload.get("pv") != _password_version(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your password was changed. Please sign in again.")
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, {
            "reason": "password_change_required",
            "message": "Change your temporary password before using QR IntelliScan."})
    if user.role in ("employee", "intern") and not request.url.path.startswith(ASSESSMENT_PATHS):
        _assert_not_in_assessment(db, user, request.url.path)
    return user


# While a person is kept inside an assessment, only these parts of the API answer until it ends. /api/assessments is
# limited further: scanning, and the assessment itself, but not the list, other assessments or earlier results.
ASSESSMENT_PATHS = ("/api/exam", "/api/assessments/scan", "/api/rescans", "/api/auth/", "/api/public", "/api/notifications",
                    "/api/support/client-errors")


def _assert_not_in_assessment(db: Session, user: User, path: str) -> None:
    from .routers.assessments import path_of
    from .services.attempts import held_in
    held = held_in(db, user.id)
    if held and not any(path.startswith(f"/api/assessments/{a.id}/") for a in held):
        a = held[0]
        raise HTTPException(423, {"reason": "assessment_locked", "assessment_id": a.id, "path": path_of(a),
                                  "message": f"“{a.title}” is running. The rest of the website opens again when you "
                                  "finish or leave it."})


def user_from_token(db: Session, token: str) -> User:
    """The same checks as get_current_user, for a WebSocket's first message (browsers cannot set its headers)."""
    payload = _decode(token)
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active or payload.get("pv") != _password_version(user) or user.must_change_password:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in again.")
    return user


def require_roles(*roles: str):
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"This action requires one of the roles: {', '.join(roles)}.")
        return user
    return dep


require_admin = require_roles("admin")
require_staff_trainer = require_roles("admin", "trainer")


# --------------------------------------------------------------------------- login throttle
class LoginThrottle:
    """Simple in-memory throttle: max 8 failed attempts per (ip, username) per 10 minutes."""

    def __init__(self, limit: int = 8, window: int = 600):
        self.limit, self.window = limit, window
        self.failures: dict[str, deque] = defaultdict(deque)

    def _key(self, request: Request, username: str) -> str:
        ip = request.client.host if request.client else "?"
        return f"{ip}:{username.lower()}"

    def check(self, request: Request, username: str) -> None:
        q = self.failures[self._key(request, username)]
        now = time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many failed sign-in attempts. Try again in a few minutes.")

    def fail(self, request: Request, username: str) -> None:
        self.failures[self._key(request, username)].append(time.monotonic())

    def reset(self, request: Request, username: str) -> None:
        self.failures.pop(self._key(request, username), None)


login_throttle = LoginThrottle()

