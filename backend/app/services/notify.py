"""In-app notifications. Only in-app delivery exists: no e-mail or SMS service is configured, so nothing here
claims a message was sent anywhere else."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Notification, User


def admins(db: Session) -> list[User]:
    return list(db.scalars(select(User).where(User.role == "admin", User.is_active.is_(True))))


def tech_support(db: Session) -> list[User]:
    return list(db.scalars(select(User).where(User.role == "tech_support", User.is_active.is_(True))))


def technical_staff(db: Session) -> list[User]:
    """Technical Support users, or the administrators when no Technical Support user exists."""
    return tech_support(db) or admins(db)


def incident_watchers(db: Session) -> list[User]:
    """Critical incidents go to administrators and Technical Support."""
    seen, out = set(), []
    for u in admins(db) + tech_support(db):
        if u.id not in seen:
            seen.add(u.id)
            out.append(u)
    return out


def send(db: Session, users: Iterable[User | int | None], kind: str, title: str, body: str | None = None,
         link: str | None = None, *, exclude: int | None = None) -> int:
    ids = set()
    for u in users:
        uid = u.id if isinstance(u, User) else u
        if uid and uid != exclude:
            ids.add(uid)
    for uid in ids:
        db.add(Notification(user_id=uid, kind=kind, title=title[:200], body=(body or None) and body[:500],
                            link=link))
    return len(ids)
