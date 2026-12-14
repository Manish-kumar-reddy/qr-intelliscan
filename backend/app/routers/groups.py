"""Groups and batches: reusable lists of employees and interns (training classes, batches, teams).

Administrators manage every group. A trainer manages the groups they own: nobody else's group is listed, opened or used
in an assessment by them. A person may belong to any number of groups.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Employee, GroupMember, InternProfile, ParticipantGroup, User
from ..security import require_staff_trainer
from ..services import audience as aud_svc
from ..services import employee_import as files
from ..utils import audit, iso_utc, now_utc

router = APIRouter(prefix="/api/groups", tags=["Groups & batches"])


class GroupIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str | None = Field(None, max_length=500)
    trainer_id: int | None = None                  # administrators choose the owner; a trainer always owns their groups
    is_active: bool = True


class MembersIn(BaseModel):
    user_ids: list[int] = Field(..., min_length=1, max_length=2000)


# --------------------------------------------------------------------------- helpers
def _group(db: Session, gid: int, user: User) -> ParticipantGroup:
    g = db.get(ParticipantGroup, gid)
    if g is None or not aud_svc.may_use_group(user, g):
        raise HTTPException(404, "Group not found.")
    return g


def _status(g: ParticipantGroup) -> str:
    return "archived" if g.archived_at else "active" if g.is_active else "inactive"


def listing(db: Session, user: User) -> list[dict]:
    active = case((User.is_active.is_(True), 1), else_=0)
    counts = {gid: (int(n), int(a or 0), int(e or 0)) for gid, n, a, e in db.execute(
        select(GroupMember.group_id, func.count(GroupMember.id), func.sum(active),
               func.sum(case((User.role == "employee", 1), else_=0)))
        .join(User, User.id == GroupMember.user_id).group_by(GroupMember.group_id))}
    stmt = select(ParticipantGroup).order_by(func.lower(ParticipantGroup.name))
    if user.role != "admin":
        stmt = stmt.where(ParticipantGroup.trainer_id == user.id)
    out = []
    for g in db.scalars(stmt):
        n, a, e = counts.get(g.id, (0, 0, 0))
        out.append({"id": g.id, "name": g.name, "description": g.description, "trainer_id": g.trainer_id,
                    "trainer": g.trainer.full_name if g.trainer else None, "status": _status(g), "members": n,
                    "active_members": a, "employees": e, "interns": n - e, "created_at": iso_utc(g.created_at)})
    return out


def _people():
    return (select(User.id, User.full_name, User.username, User.role, User.is_active, Employee.employee_code,
                   Employee.department, InternProfile.intern_code, InternProfile.batch)
            .outerjoin(Employee, Employee.user_id == User.id).outerjoin(InternProfile, InternProfile.user_id == User.id)
            .where(User.role.in_(aud_svc.ROLES)).order_by(func.lower(User.full_name)))


def _person(r) -> dict:
    return {"id": r.id, "full_name": r.full_name, "role": r.role, "is_active": r.is_active,
            "code": r.employee_code or r.intern_code or r.username, "unit": r.department or r.batch}


def _out(db: Session, g: ParticipantGroup, user: User) -> dict:
    base = next(x for x in listing(db, user) if x["id"] == g.id)
    rows = db.execute(_people().add_columns(GroupMember.added_at).join(GroupMember, GroupMember.user_id == User.id)
                      .where(GroupMember.group_id == g.id)).all()
    return {**base, "people": [{**_person(r), "added_at": iso_utc(r.added_at)} for r in rows]}


def _owner(db: Session, body: GroupIn, user: User) -> int | None:
    if user.role != "admin":
        return user.id
    if body.trainer_id is None:
        return None
    t = db.get(User, body.trainer_id)
    if t is None or t.role not in ("trainer", "admin") or not t.is_active:
        raise HTTPException(422, "Choose an active trainer.")
    return t.id


def _assert_name(db: Session, name: str, owner: int | None, ignore: int | None = None) -> str:
    name = " ".join(name.split())
    if len(name) < 2:
        raise HTTPException(422, "Give the group a name.")
    same = select(ParticipantGroup.id).where(func.lower(ParticipantGroup.name) == name.lower(),
                                             ParticipantGroup.archived_at.is_(None),
                                             ParticipantGroup.trainer_id.is_(None) if owner is None
                                             else ParticipantGroup.trainer_id == owner)
    if db.scalar(same.where(ParticipantGroup.id != (ignore or -1)).limit(1)):
        raise HTTPException(409, f"This trainer already has a group called “{name}”.")
    return name


def _add(db: Session, g: ParticipantGroup, ids: set[int], user: User) -> tuple[int, int, int]:
    """(added, already members, not an employee or intern)."""
    valid = set(db.scalars(select(User.id).where(User.id.in_(ids or {-1}), User.role.in_(aud_svc.ROLES))))
    have = set(db.scalars(select(GroupMember.user_id).where(GroupMember.group_id == g.id)))
    new = valid - have
    db.add_all(GroupMember(group_id=g.id, user_id=uid, added_by=user.id) for uid in sorted(new))
    g.updated_at = now_utc()
    db.flush()
    return len(new), len(valid & have), len(ids - valid)


def _assert_open(g: ParticipantGroup) -> None:
    if g.archived_at:
        raise HTTPException(409, "This group is archived. Restore it before changing it.")


# --------------------------------------------------------------------------- endpoints
@router.get("", summary="Groups I may manage")
def list_groups(user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    return listing(db, user)


@router.post("", status_code=201, summary="Create a group")
def create(body: GroupIn, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    owner = _owner(db, body, user)
    g = ParticipantGroup(name=_assert_name(db, body.name, owner), description=(body.description or "").strip() or None,
                         trainer_id=owner, is_active=body.is_active, created_by=user.id)
    db.add(g)
    db.flush()
    audit(db, user, "group.created", f"Created group “{g.name}”", entity_type="group", entity_id=g.id, request=request)
    db.commit()
    return _out(db, g, user)


@router.get("/trainers", summary="Trainers a group can be assigned to")
def trainers(user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    if user.role != "admin":
        return [{"id": user.id, "full_name": user.full_name}]
    return [{"id": i, "full_name": n} for i, n in db.execute(
        select(User.id, User.full_name).where(User.role.in_(("trainer", "admin")), User.is_active.is_(True))
        .order_by(User.full_name))]


@router.get("/people", summary="Search employees and interns to add")
def people(q: str = "", role: str = "", unit: str = "", group_id: int | None = None, limit: int = 50,
           user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    stmt = _people().where(User.is_active.is_(True))
    for word in q.lower().split()[:5]:
        like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(*[func.lower(c).like(like, escape="\\") for c in (
            User.full_name, User.username, Employee.employee_code, InternProfile.intern_code, Employee.department,
            InternProfile.batch)]))
    if role in aud_svc.ROLES:
        stmt = stmt.where(User.role == role)
    if unit:
        stmt = stmt.where(or_(Employee.department == unit, InternProfile.batch == unit))
    if group_id is not None:
        g = _group(db, group_id, user)
        stmt = stmt.where(User.id.not_in(select(GroupMember.user_id).where(GroupMember.group_id == g.id)))
    return [_person(r) for r in db.execute(stmt.limit(max(1, min(limit, 500))))]


@router.get("/{gid}", summary="One group with its members")
def detail(gid: int, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    return _out(db, _group(db, gid, user), user)


@router.put("/{gid}", summary="Change name, description, trainer or active status")
def edit(gid: int, body: GroupIn, request: Request, user: User = Depends(require_staff_trainer),
         db: Session = Depends(get_db)):
    g = _group(db, gid, user)
    _assert_open(g)
    owner = _owner(db, body, user)
    g.name, g.trainer_id = _assert_name(db, body.name, owner, g.id), owner
    g.description, g.is_active = (body.description or "").strip() or None, body.is_active
    audit(db, user, "group.updated", f"Edited group “{g.name}”", entity_type="group", entity_id=g.id, request=request)
    db.commit()
    db.refresh(g)
    return _out(db, g, user)


@router.post("/{gid}/archive", summary="Archive or restore a group (members and past assessments are kept)")
def archive(gid: int, archived: bool, request: Request, user: User = Depends(require_staff_trainer),
            db: Session = Depends(get_db)):
    g = _group(db, gid, user)
    if not archived:
        _assert_name(db, g.name, g.trainer_id, g.id)
    g.archived_at = now_utc() if archived else None
    audit(db, user, "group.archived" if archived else "group.restored", f"{'Archived' if archived else 'Restored'} group "
          f"“{g.name}”", entity_type="group", entity_id=g.id, request=request)
    db.commit()
    return _out(db, g, user)


@router.post("/{gid}/members", summary="Add people (already added people are skipped)")
def add_members(gid: int, body: MembersIn, request: Request, user: User = Depends(require_staff_trainer),
                db: Session = Depends(get_db)):
    g = _group(db, gid, user)
    _assert_open(g)
    added, already, invalid = _add(db, g, set(body.user_ids), user)
    audit(db, user, "group.members_added", f"Added {added} to group “{g.name}”", entity_type="group", entity_id=g.id,
          request=request)
    db.commit()
    return {**_out(db, g, user), "added": added, "already": already, "invalid": invalid}


@router.post("/{gid}/members/remove", summary="Remove people from the group (their accounts are not changed)")
def remove_members(gid: int, body: MembersIn, request: Request, user: User = Depends(require_staff_trainer),
                   db: Session = Depends(get_db)):
    g = _group(db, gid, user)
    _assert_open(g)
    rows = list(db.scalars(select(GroupMember).where(GroupMember.group_id == g.id,
                                                     GroupMember.user_id.in_(set(body.user_ids)))))
    for m in rows:
        db.delete(m)
    audit(db, user, "group.members_removed", f"Removed {len(rows)} from group “{g.name}”", entity_type="group",
          entity_id=g.id, request=request)
    db.commit()
    return {**_out(db, g, user), "removed": len(rows)}


ID_COLUMNS = ("employee id", "employee code", "intern id", "intern code", "id", "code", "username", "user name",
              "company email", "email", "email id", "e mail")


@router.post("/{gid}/import", summary="Add members from a CSV or Excel list of IDs, usernames or e-mail addresses")
async def import_members(gid: int, request: Request, file: UploadFile = File(...), dry_run: bool = Form(True),
                         user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    """Only existing accounts are matched; nothing is created. The file itself is not stored."""
    g = _group(db, gid, user)
    _assert_open(g)
    raw = await file.read(files.MAX_BYTES + 1)
    try:
        data = files.parse_upload(file.filename or "", raw)
    except files.ImportFileError as e:
        raise HTTPException(422, str(e)) from None
    cols = [c for c in data["columns"] if files._norm_header(c) in ID_COLUMNS]
    at = [data["columns"].index(c) for c in cols]
    if not cols:
        raise HTTPException(422, "No ID column found. Use a column called Employee ID, Intern ID, Username or Email.")
    index: dict[str, int] = {}
    for r in db.execute(_people().add_columns(User.email).where(User.is_active.is_(True))):
        for key in (r.employee_code, r.intern_code, r.username, r.email):
            if key:
                index.setdefault(str(key).strip().lower(), r.id)
    ids, unknown = set(), []
    for i, row in enumerate(data["rows"], 2):
        values = [row[n].strip() for n in at]
        values = [v for v in values if v]
        if not values:
            continue
        uid = next((index[v.lower()] for v in values if v.lower() in index), None)
        if uid is None:
            unknown.append({"row": i, "value": values[0][:80]})
        else:
            ids.add(uid)
    have = set(db.scalars(select(GroupMember.user_id).where(GroupMember.group_id == g.id)))
    found = [_person(r) for r in db.execute(_people().where(User.id.in_(ids - have or {-1})))]
    out = {"matched": len(ids), "already": len(ids & have), "new": found, "unknown": unknown[:200],
           "unknown_count": len(unknown), "columns": cols, "imported": False}
    if dry_run:
        return out
    added, _, _ = _add(db, g, ids, user)
    audit(db, user, "group.members_imported", f"Imported {added} people into group “{g.name}”", entity_type="group",
          entity_id=g.id, request=request)
    db.commit()
    return {**out, "imported": True, "added": added}
