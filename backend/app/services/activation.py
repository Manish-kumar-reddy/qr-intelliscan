"""Single-use, expiring account-activation links.

- The token is 256 random bits (secrets.token_urlsafe(32)). Only its SHA-256 hash is stored, so a database leak or a
  backup does not reveal usable links. The raw token exists only inside the delivered link.
- The link carries the token in the URL *fragment* (/activate#<token>). Browsers never send fragments to servers, so
  the token never appears in web-server or proxy access logs; the page posts it in a JSON body.
- Issuing a new link revokes every earlier unused one for that user. Using a link marks it used with a conditional
  UPDATE (... WHERE used_at IS NULL AND revoked_at IS NULL), so two simultaneous attempts cannot both succeed.
- An account waiting for activation has an unusable password hash (it can never match any password).
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import AccountActivation, User
from ..security import hash_password, validate_password_strength
from ..utils import now_utc
from . import onboarding_settings as ons

PENDING_HASH_PREFIX = "!activation-pending:"


def unusable_hash() -> str:
    return PENDING_HASH_PREFIX + secrets.token_hex(16)


def is_pending(user: User) -> bool:
    return (user.password_hash or "").startswith(PENDING_HASH_PREFIX)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def revoke_except(db: Session, user_id: int, keep_id: int | None = None) -> None:
    stmt = update(AccountActivation).where(AccountActivation.user_id == user_id, AccountActivation.used_at.is_(None),
                                           AccountActivation.revoked_at.is_(None))
    if keep_id is not None:
        stmt = stmt.where(AccountActivation.id != keep_id)
    db.execute(stmt.values(revoked_at=now_utc()).execution_options(synchronize_session=False))


def issue(db: Session, user: User, created_by: User | None = None, *,
          revoke_others: bool = True) -> tuple[AccountActivation, str]:
    """New link for `user`. With revoke_others, earlier unused links stop working (callers that are not sure the new
    link will reach the person - a failed e-mail, a WhatsApp share - revoke later, or leave them: any link used
    first revokes all the others). Returns (row, raw token)."""
    now = now_utc()
    if revoke_others:
        revoke_except(db, user.id)
    token = secrets.token_urlsafe(32)
    hours = int(ons.get(db)["activation_hours"])
    row = AccountActivation(user_id=user.id, token_hash=_hash(token), created_at=now,
                            expires_at=now + timedelta(hours=hours), created_by=created_by.id if created_by else None)
    db.add(row)
    db.flush()
    return row, token


def link(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}/activate#{token}"


def _find(db: Session, token: str) -> AccountActivation | None:
    if not token or len(token) > 100:
        return None
    return db.scalar(select(AccountActivation).where(AccountActivation.token_hash == _hash(token)))


GONE = "This activation link is not valid. It may have been replaced by a newer link. Ask your administrator to " \
       "send a new one."


def check(db: Session, token: str) -> AccountActivation:
    row = _find(db, token)
    if row is None or row.revoked_at is not None:
        raise HTTPException(404, {"reason": "invalid", "message": GONE})
    if row.used_at is not None:
        raise HTTPException(410, {"reason": "used", "message": "This activation link has already been used. Sign "
                                  "in with your username and the password you chose."})
    if now_utc() > row.expires_at:
        raise HTTPException(410, {"reason": "expired", "message": "This activation link has expired. Ask your "
                                  "administrator to send a new one."})
    if not row.user or not row.user.is_active:
        raise HTTPException(403, {"reason": "inactive", "message": "This account is not active. Contact your "
                                  "administrator."})
    return row


def activate(db: Session, token: str, password: str) -> User:
    row = check(db, token)
    user = row.user
    validate_password_strength(password, user.username, user.email)
    now = now_utc()
    res = db.execute(update(AccountActivation).where(AccountActivation.id == row.id,
                                                     AccountActivation.used_at.is_(None),
                                                     AccountActivation.revoked_at.is_(None))
                     .values(used_at=now).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        raise HTTPException(410, {"reason": "used", "message": "This activation link has already been used."})
    user.password_hash = hash_password(password)
    user.must_change_password = False
    user.temp_password_expires_at = None
    user.password_changed_at = now
    # Any other outstanding link for this account is no longer needed.
    db.execute(update(AccountActivation).where(AccountActivation.user_id == user.id,
                                               AccountActivation.used_at.is_(None),
                                               AccountActivation.revoked_at.is_(None))
               .values(revoked_at=now).execution_options(synchronize_session=False))
    return user


def state(db: Session, user: User) -> dict:
    """Activation status for administrators (never the token)."""
    last = db.scalar(select(AccountActivation).where(AccountActivation.user_id == user.id)
                     .order_by(AccountActivation.id.desc()))
    if not is_pending(user):
        if user.must_change_password:                    # a temporary password is outstanding
            return {"status": "temporary_password", "expires_at": user.temp_password_expires_at}
        return {"status": "active", "expires_at": None}
    if last is None:
        return {"status": "no_link", "expires_at": None}
    if last.revoked_at is None and last.used_at is None and now_utc() <= last.expires_at:
        return {"status": "link_sent", "expires_at": last.expires_at}
    return {"status": "link_expired", "expires_at": last.expires_at}
