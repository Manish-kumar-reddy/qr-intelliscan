"""Access for the projector window: a key that opens the presentation of one assessment and nothing else.

The key is signed with the server's secret but has another issuer than a sign-in, so no other endpoint accepts it, and
the projector accepts no sign-in. Nothing can be changed with it. It is checked again on every use: it stops working when
the person who opened the projector is deactivated, changes the password, loses the role or may no longer manage the
assessment. When the assessment ends, the presentation is empty (see routers/projector.py).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..models import Assessment, Question, User
from ..security import ALGORITHM, _password_version

ISSUER = "qr-intelliscan-projector"
HOURS = 12
GONE = "This projector window is no longer connected. Open it again from the live assessment page."


def may_present(user: User | None, a: Assessment | None) -> bool:
    return bool(user and a and user.is_active and not user.must_change_password and user.role in ("admin", "trainer")
                and (user.role == "admin" or a.created_by == user.id))


def new_key(user: User, a: Assessment) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "aid": a.id, "sid": secrets.token_hex(6), "pv": _password_version(user),
                       "iat": now, "exp": now + timedelta(hours=HOURS), "iss": ISSUER},
                      get_settings().jwt_secret, algorithm=ALGORITHM)


def open_key(db: Session, key: str) -> tuple[Assessment, str]:
    """(assessment, id of this projector window) or 401."""
    gone = HTTPException(401, {"reason": "projector_closed", "message": GONE})
    try:
        c = jwt.decode(key, get_settings().jwt_secret, algorithms=[ALGORITHM], issuer=ISSUER)
        aid, uid, sid = int(c["aid"]), int(c["sub"]), str(c["sid"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise gone
    user = db.get(User, uid)
    a = db.get(Assessment, aid, options=[selectinload(Assessment.questions).selectinload(Question.options)])
    if not may_present(user, a) or c.get("pv") != _password_version(user) or a.status == "draft":
        raise gone
    return a, sid
