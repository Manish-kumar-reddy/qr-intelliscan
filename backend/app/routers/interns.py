"""Interns: the signed-in intern's own identity (My ID Card) and the administrators' intern list with bulk exports.

Intern records are created by approving an intern onboarding form (Collect & share), by **Add intern**, or by
linking a record to an existing intern account that has none (legacy accounts from before the Intern module). Linking
never invents personal details: only what the administrator enters is stored, and the ID card waits until the
required details are complete. The QR link kind stays "s" so every intern QR code printed before the
Student -> Intern rename keeps working.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import InternProfile, Submission, User
from ..security import get_current_user, require_admin
from ..services import activation, delivery, idgen
from ..services import employee_import as imp
from ..services import onboarding_settings as ons
from ..services.accounts import assert_available, normalize_email, normalize_name
from ..services.collect import intern_card
from ..services.company import get_company
from ..services.id_cards import card_logo, card_site, cards_zip, qr_zip
from ..services.uploads import upload_url
from ..utils import audit, iso_utc, qr_url

router = APIRouter(prefix="/api/interns", tags=["Interns"])

# Printed on the emerald ID card; without them the card would show blanks, so it waits until they are filled in.
CARD_FIELDS = {"department": "Department", "designation": "Designation", "joined_on": "Date of joining",
               "end_on": "Internship end date"}


def missing_fields(p: InternProfile) -> list[str]:
    return [label for f, label in CARD_FIELDS.items() if not getattr(p, f)]


def intern_out(p: InternProfile, request: Request | None = None, *, confidential: bool = True) -> dict:
    out = {
        "id": p.id, "intern_code": p.intern_code, "full_name": p.full_name, "department": p.department,
        "designation": p.designation, "institution": p.institution, "program": p.program or None, "batch": p.batch,
        "joined_on": p.joined_on.isoformat() if p.joined_on else None,
        "end_on": p.end_on.isoformat() if p.end_on else None,
        "photo_url": upload_url(p.photo_path), "show_photo_public": p.show_photo_public,
        "qr_token": p.qr_token, "qr_url": qr_url("s", p.qr_token, request),
        "qr_image": f"/api/public/qr/s/{p.qr_token}.png",
        "user_id": p.user_id, "username": p.user.username if p.user else None,
        "email": p.user.email if p.user else None, "is_active": bool(p.user and p.user.is_active),
        "created_at": iso_utc(p.created_at),
        "missing": missing_fields(p),
    }
    if confidential:
        out.update(phone=p.phone, roll_number=p.roll_number, blood_group=p.blood_group)
    return out


def _mine(user: User, db: Session) -> InternProfile:
    p = db.scalar(select(InternProfile).where(InternProfile.user_id == user.id))
    if p is None:
        raise HTTPException(404, "No intern record is linked to your account.")
    return p


def _file(content: bytes, name: str, media: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                        "Cache-Control": "no-store"})


@router.get("/me", summary="Intern record of the signed-in user")
def me(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return intern_out(_mine(user, db), request)


@router.get("/me/id-card.{fmt}", summary="My intern ID card (server-rendered PNG or print-ready PDF)")
def my_card(fmt: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if fmt not in ("png", "pdf"):
        raise HTTPException(404, "Use .png or .pdf")
    p = _mine(user, db)
    if missing_fields(p):
        raise HTTPException(409, {"reason": "incomplete", "missing": missing_fields(p),
                                  "message": "Your ID card is available once an administrator adds: "
                                             + ", ".join(missing_fields(p)) + "."})
    person = delivery.person_for(db, user)
    png, pdf, base = delivery.card_files(db, person)
    return _file(png if fmt == "png" else pdf, f"{base}.{fmt}", "image/png" if fmt == "png" else "application/pdf")


@router.get("", summary="All interns (admin)")
def list_interns(request: Request, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(InternProfile).options(selectinload(InternProfile.user)).order_by(InternProfile.full_name))
    out = [intern_out(p, request) for p in rows]
    summary = delivery.summary_for(db, [x["user_id"] for x in out])
    for x in out:
        x["email_delivery"] = (summary.get(x["user_id"]) or {}).get("email")
    return out


def _chosen(db: Session, ids: str | None) -> list[InternProfile]:
    stmt = select(InternProfile).order_by(InternProfile.intern_code)
    if ids:
        try:
            wanted = {int(x) for x in ids.split(",") if x.strip()}
        except ValueError:
            raise HTTPException(422, "ids must be comma-separated numbers.")
        stmt = stmt.where(InternProfile.id.in_(wanted or {-1}))
    else:
        stmt = stmt.join(User, User.id == InternProfile.user_id).where(User.is_active.is_(True))
    out = list(db.scalars(stmt))
    if len(out) > 2000:
        raise HTTPException(422, "Too many interns for one download (max 2000).")
    if not out:
        raise HTTPException(404, "No interns to export.")
    return out


@router.get("/exports/qr.zip", summary="Intern QR codes as a ZIP (all active, or chosen ids)")
def export_qr(request: Request, ids: str | None = None, admin: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    people = [intern_card(p) for p in _chosen(db, ids)]
    audit(db, admin, "interns.qr_exported", f"Downloaded {len(people)} intern QR code(s)", request=request)
    db.commit()
    return _file(qr_zip(people, lambda p: qr_url("s", p.qr_token, request)), "intern-qr-codes.zip", "application/zip")


@router.get("/exports/id-cards.zip", summary="Intern ID cards: emerald PNG per intern + print-ready A4 PDF")
def export_cards(request: Request, ids: str | None = None, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    people = [intern_card(p) for p in _chosen(db, ids)]
    c = get_company(db)
    audit(db, admin, "interns.cards_exported", f"Downloaded {len(people)} intern ID card(s)", request=request)
    db.commit()
    return _file(cards_zip(people, c.name, lambda p: qr_url("s", p.qr_token, request), card_site(c.website),
                           badge="INTERN", id_label="Intern ID", logo=card_logo(c), theme="emerald"),
                 "intern-id-cards.zip", "application/zip")


# --------------------------------------------------------------------------- create, link and edit (admin)
class InternDetails(BaseModel):
    full_name: str | None = Field(None, max_length=120)
    department: str | None = Field(None, max_length=120)
    designation: str | None = Field(None, max_length=120)
    institution: str | None = Field(None, max_length=160)
    roll_number: str | None = Field(None, max_length=40)
    phone: str | None = Field(None, max_length=40)
    joined_on: date | None = None
    end_on: date | None = None
    blood_group: str | None = Field(None, max_length=24)

    @field_validator("full_name", "department", "designation", "institution", "roll_number", "phone", "blood_group",
                     mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v


class LinkIn(InternDetails):
    user_id: int


class CreateIn(InternDetails):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str | None = Field(None, max_length=160)
    department: str = Field(..., min_length=1, max_length=120)
    designation: str = Field(..., min_length=1, max_length=120)
    joined_on: date
    end_on: date
    # Same choice as onboarding: a single-use activation link (default; no password ever leaves the server) or a
    # temporary password shown once to the administrator.
    credential_method: Literal["activation", "temporary_password"] = "activation"


def _apply(p: InternProfile, d: dict) -> None:
    if "blood_group" in d and d["blood_group"]:
        d["blood_group"] = imp.parse_blood_group(d["blood_group"])
    if "full_name" in d:
        if not d["full_name"]:
            raise HTTPException(422, {"field": "full_name", "message": "The name cannot be empty."})
        d["full_name"] = normalize_name(d["full_name"])
    for k, v in d.items():
        setattr(p, k, v)
    if p.joined_on and p.end_on and p.end_on < p.joined_on:
        raise HTTPException(422, {"field": "end_on", "message": "The internship end date must be on or after the "
                                                                 "date of joining."})


def _detail_log(d: dict) -> dict:
    return {k: ("(changed)" if k in ("phone", "blood_group", "roll_number") else str(v)) for k, v in d.items()}


@router.get("/unlinked", summary="Intern accounts that have no intern record yet (admin)")
def unlinked(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    linked = select(InternProfile.user_id)
    users = db.scalars(select(User).where(User.role == "intern", User.id.not_in(linked)).order_by(User.username))
    counts = dict(db.execute(select(Submission.intern_id, func.count()).group_by(Submission.intern_id)).all())
    return [{"user_id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email,
             "is_active": u.is_active, "created_at": iso_utc(u.created_at), "last_login_at": iso_utc(u.last_login_at),
             "answers": counts.get(u.id, 0)} for u in users]


@router.post("/link", status_code=201, summary="Create the intern record for an existing intern account (admin)")
def link_existing(body: LinkIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Gives a legacy intern account an AISINT ID and QR identity. The account's username, password, history and
    answers are not touched; only the details entered here are stored (nothing is guessed)."""
    u = db.get(User, body.user_id)
    if not u or u.role != "intern":
        raise HTTPException(404, "No intern account with that id.")
    if db.scalar(select(InternProfile.id).where(InternProfile.user_id == u.id)):
        raise HTTPException(409, {"reason": "already_linked", "message": f"{u.full_name} already has an intern record."})
    p = InternProfile(user_id=u.id, intern_code=idgen.allocate(db, "intern", check_username=False),
                      full_name=u.full_name, program="")
    d = body.model_dump(exclude={"user_id"}, exclude_unset=True)
    d = {k: v for k, v in d.items() if v is not None}
    _apply(p, d)
    u.full_name = p.full_name
    db.add(p)
    db.flush()
    audit(db, admin, "intern.linked", f"Created intern record {p.intern_code} for account {u.username}",
          entity_type="intern", entity_id=p.id, details=_detail_log(d), request=request)
    db.commit()
    db.refresh(p)
    return intern_out(p, request)


@router.post("", status_code=201, summary="Add an intern: account + intern record + QR identity (admin)")
def create_intern(body: CreateIn, request: Request, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    """Same account rules as approving an onboarding form: ID-based username and, by default, an activation link
    (the intern chooses their own password; nothing secret is shown or e-mailed here). A temporary password is only
    used when the administrator explicitly chooses it. Nothing is e-mailed here; the welcome e-mail (ID card PDF,
    credential slip PDF, activation link) is sent from the Interns page when the administrator decides."""
    email = normalize_email(body.email) if body.email else None
    settings = ons.get(db)
    code = idgen.allocate(db, "intern", check_username=settings["username_from_id"])
    taken = {x.lower() for x in db.scalars(select(User.username))}
    uname = code.lower() if settings["username_from_id"] and code.lower() not in taken \
        else imp.username_for(body.full_name, taken)
    assert_available(db, uname, email)
    use_activation = body.credential_method == "activation"
    pw = None if use_activation else imp.temp_password(uname, email)
    from ..security import hash_password
    from ..utils import now_utc
    user = User(username=uname, full_name=normalize_name(body.full_name), email=email, role="intern",
                password_hash=activation.unusable_hash() if use_activation else hash_password(pw),
                must_change_password=not use_activation,
                temp_password_expires_at=None if use_activation else now_utc() + timedelta(days=imp.TEMP_PASSWORD_DAYS))
    db.add(user)
    db.flush()
    p = InternProfile(user_id=user.id, intern_code=code, full_name=user.full_name, program="")
    d = body.model_dump(exclude={"email", "credential_method"})
    _apply(p, d)
    db.add(p)
    db.flush()
    audit(db, admin, "intern.created", f"Added intern {p.full_name} ({code})", entity_type="intern",
          entity_id=p.id, details=_detail_log({k: v for k, v in d.items() if v is not None}), request=request)
    db.commit()
    db.refresh(p)
    out = intern_out(p, request)
    out["credential_method"] = "activation" if use_activation else "temporary_password"
    if pw:
        out["temp_password"] = pw             # shown once to the administrator, never stored in plain text
    return out


@router.patch("/{intern_id}", summary="Update an intern's details (admin)")
def update_intern(intern_id: int, body: InternDetails, request: Request, admin: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    p = db.get(InternProfile, intern_id)
    if not p:
        raise HTTPException(404, "Intern not found.")
    d = body.model_dump(exclude_unset=True)
    _apply(p, d)
    if p.user and "full_name" in d:
        p.user.full_name = p.full_name
    audit(db, admin, "intern.updated", f"Updated intern {p.full_name} ({p.intern_code})", entity_type="intern",
          entity_id=p.id, details=_detail_log(d), request=request)
    db.commit()
    db.refresh(p)
    return intern_out(p, request)
