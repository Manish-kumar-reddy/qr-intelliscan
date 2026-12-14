"""Who takes an assessment: the trainer's selection, the unique people behind it, and the fixed list of a session.

The selection ("Group A + Group B + Ravi, without Meena") is stored in assessments.audience. Publishing turns it into
one assessment_participants row per person. From then on only that list counts, so adding someone to a group tomorrow
cannot pull them into an exam that is running today.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Assessment, AssessmentAttempt, AssessmentParticipant, Employee, GroupMember, InternProfile, ParticipantGroup, User,
)

ROLES = ("intern", "employee")
Ids = Field(default_factory=list, max_length=2000)


class CustomAudience(BaseModel):
    """Any combination; somebody named twice still takes part once. `exclude` always wins."""
    employees: bool = False
    interns: bool = False
    groups: list[int] = Ids
    people: list[int] = Ids
    departments: list[str] = Ids
    batches: list[str] = Ids
    programs: list[str] = Ids
    exclude: list[int] = Ids


def _clean(values: list[str]) -> list[str]:
    return sorted({" ".join(v.split()) for v in values if v.strip()})


def may_use_group(user: User, g: ParticipantGroup) -> bool:
    return user.role == "admin" or g.trainer_id == user.id


def normalise_custom(db: Session, body: CustomAudience, user: User, previous: dict | None = None) -> dict:
    """Validated form to store. A trainer may name their own groups, plus any group already in this assessment."""
    ids = sorted(set(body.groups))
    kept = set((previous or {}).get("groups") or [])
    found = {g.id: g for g in db.scalars(select(ParticipantGroup).where(ParticipantGroup.id.in_(ids or [-1])))}
    for gid in ids:
        g = found.get(gid)
        if g is None or not (may_use_group(user, g) or gid in kept):
            raise HTTPException(422, "One of the groups does not exist or belongs to another trainer.")
        if (g.archived_at or not g.is_active) and gid not in kept:
            raise HTTPException(422, f"The group “{g.name}” is not active.")
    out = {"mode": "custom", "values": [], "employees": body.employees, "interns": body.interns, "groups": ids,
           "people": sorted(set(body.people)), "departments": _clean(body.departments), "batches": _clean(body.batches),
           "programs": _clean(body.programs), "exclude": sorted(set(body.exclude)),
           "group_names": [found[i].name for i in ids]}
    if not any(out[k] for k in ("employees", "interns", "groups", "people", "departments", "batches", "programs")):
        raise HTTPException(422, "Choose at least one group, department, class or person.")
    return out


def resolve(db: Session, aud: dict | None) -> dict[int, list[str]]:
    """{user id: why they are in}, active employees and interns only. Accepts every audience format."""
    aud = aud or {"mode": "all"}
    mode, values = aud.get("mode") or "all", aud.get("values") or []
    if mode != "custom":
        aud = {"all": {"interns": True}, "everyone": {"interns": True, "employees": True}, "employees": {"employees": True},
               "interns": {"people": values}, "people": {"people": values}, "departments": {"departments": values},
               "batches": {"batches": values}, "programs": {"programs": values}}.get(mode, {})
    out: dict[int, list[str]] = {}

    def add(stmt, label) -> None:
        for row in db.execute(stmt.where(User.is_active.is_(True), User.role.in_(ROLES))):
            why = label if isinstance(label, str) else label(row)
            if why not in out.setdefault(row[0], []):
                out[row[0]].append(why)
    for gid, name in db.execute(select(ParticipantGroup.id, ParticipantGroup.name)
                                .where(ParticipantGroup.id.in_(aud.get("groups") or [-1]))
                                .order_by(ParticipantGroup.name)).all():
        add(select(User.id).join(GroupMember, GroupMember.user_id == User.id).where(GroupMember.group_id == gid),
            f"Group: {name}")
    if aud.get("employees"):
        add(select(User.id).where(User.role == "employee"), "All employees")
    if aud.get("interns"):
        add(select(User.id).where(User.role == "intern"), "All interns")
    if aud.get("departments"):
        add(select(User.id, Employee.department).join(Employee, Employee.user_id == User.id)
            .where(User.role == "employee", Employee.department.in_(aud["departments"])), lambda r: f"Department: {r[1]}")
    for key, col, label in (("batches", InternProfile.batch, "Class"), ("programs", InternProfile.program, "Programme")):
        if aud.get(key):
            add(select(User.id, col).join(InternProfile, InternProfile.user_id == User.id)
                .where(User.role == "intern", col.in_(aud[key])), lambda r, lb=label: f"{lb}: {r[1]}")
    if aud.get("people"):
        people = select(User.id).where(User.id.in_([int(v) for v in aud["people"]]))
        add(people.where(User.role == "intern") if mode == "interns" else people, "Selected")
    for uid in aud.get("exclude") or []:
        out.pop(int(uid), None)
    return out


def summary(aud: dict) -> str:
    parts = list(aud.get("group_names") or [])
    if aud.get("employees"):
        parts.append("All employees")
    if aud.get("interns"):
        parts.append("All interns")
    parts += [*(aud.get("departments") or []), *(aud.get("batches") or []), *(aud.get("programs") or [])]
    n, x = len(aud.get("people") or []), len(aud.get("exclude") or [])
    if n:
        parts.append(f"{n} selected {'people' if n != 1 else 'person'}")
    text = ", ".join(parts[:4]) + (f" +{len(parts) - 4} more" if len(parts) > 4 else "")
    return text + (f", without {x}" if x else "")


def freeze(db: Session, a: Assessment, at: datetime) -> int:
    """Fix the participant list. People who already started stay on it whatever the new selection says."""
    want = resolve(db, a.audience)
    started = set(db.scalars(select(AssessmentAttempt.user_id).where(AssessmentAttempt.assessment_id == a.id)))
    have = {p.user_id: p for p in db.scalars(select(AssessmentParticipant)
                                             .where(AssessmentParticipant.assessment_id == a.id))}
    for uid, p in have.items():
        if uid in want:
            p.via = want[uid]
        elif uid not in started:
            db.delete(p)
    for uid in want.keys() - have.keys():
        db.add(AssessmentParticipant(assessment_id=a.id, user_id=uid, via=want[uid], created_at=at))
    for uid in started - want.keys() - have.keys():
        db.add(AssessmentParticipant(assessment_id=a.id, user_id=uid, via=["Already started"], created_at=at))
    a.participants_frozen_at = at
    db.flush()
    return len(want.keys() | started)


def row(db: Session, aid: int, uid: int) -> AssessmentParticipant | None:
    return db.scalar(select(AssessmentParticipant).where(AssessmentParticipant.assessment_id == aid,
                                                         AssessmentParticipant.user_id == uid))
