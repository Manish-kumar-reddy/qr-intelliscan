"""Interns: the signed-in intern's own identity (My ID Card) and the administrators' intern list with bulk exports.

Intern records are created by approving an intern onboarding form (Collect & share). The QR link kind stays "s" so
every intern QR code printed before the Student -> Intern rename keeps working.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import InternProfile, User
from ..security import get_current_user, require_admin
from ..services import delivery
from ..services.collect import intern_card
from ..services.company import get_company
from ..services.id_cards import card_logo, card_site, cards_zip, qr_zip
from ..services.uploads import upload_url
from ..utils import audit, iso_utc, qr_url

router = APIRouter(prefix="/api/interns", tags=["Interns"])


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
    _mine(user, db)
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
