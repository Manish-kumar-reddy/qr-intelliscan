"""Unauthenticated endpoints: scanned employee profiles, QR images, client configuration."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import AnswerOption, Employee, MeetingRoom, InternProfile
from ..services import branding, question_codes
from ..services.company import branding_dict, company_dict, get_company, is_verified, public_company, public_email
from ..services.qr import make_png
from ..services.uploads import upload_url
from ..utils import get_setting, now_utc, public_base_url, qr_url

router = APIRouter(prefix="/api/public", tags=["Public"])


@router.get("/config", summary="Client configuration (no secrets)")
def config(request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    base = public_base_url(request)
    return {
        "app_name": s.app_name, "environment": s.app_env, "timezone": s.timezone,
        "public_app_url": base,
        "public_url_source": "env" if s.public_app_url else ("settings" if get_setting(db, "public_app_url") else "request"),
        "public_url_is_local": any(h in base for h in ("localhost", "127.0.0.1")),
        "attendance_windows": get_setting(db, "attendance_windows"),
        "company_name": get_company(db).name,
        "branding": branding_dict(get_company(db)),
    }


@router.get("/company", summary="Public company information (approved sections only)")
def company_public(db: Session = Depends(get_db)):
    return public_company(company_dict(db))


@router.get("/branding", summary="Company name and logo URLs for every screen")
def branding_info(db: Session = Depends(get_db)):
    return branding_dict(get_company(db))


@router.get("/branding/{slot}.png", summary="Company logo (logo, logo-dark) or square icon (icon)")
def branding_image(slot: str, v: str | None = None, db: Session = Depends(get_db)):
    field = {"logo": "logo_path", "logo-dark": "logo_dark_path", "icon": "icon_path"}.get(slot)
    if not field:
        raise HTTPException(404, "Unknown logo.")
    data = branding.web_image(getattr(get_company(db), field), square=slot == "icon")
    if not data:
        raise HTTPException(404, "No logo has been set.")
    # The URL carries a content version (?v=...), so a changed logo gets a new URL: versioned responses can be cached
    # for a year; the bare URL only for a day.
    cache = "public, max-age=31536000, immutable" if v else "public, max-age=86400"
    return Response(data, media_type="image/png", headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


@router.get("/employees/{token}", summary="Public employee profile opened by scanning an ID QR")
def public_employee(token: str, db: Session = Depends(get_db)):
    e = db.scalar(select(Employee).where(Employee.qr_token == token))
    if not e:
        raise HTTPException(404, "This QR code is not linked to any employee.")
    company = public_company(company_dict(db))
    if not is_verified(e):
        raise HTTPException(410, f"This ID card is no longer active at {company['name']}.")
    # Only approved, non-confidential fields are exposed: never personal phone, personal e-mail, attendance,
    # login details or anything else from the employee record.
    return {
        "employee": {
            "full_name": e.full_name, "employee_code": e.employee_code, "designation": e.designation,
            "department": e.department,
            "photo_url": upload_url(e.photo_path) if e.show_photo_public else None,
            "work_email": public_email(e),
            "work_phone": (e.work_phone or "").strip() or None if e.show_phone_public else None,
            "verified": True,
        },
        "company": company,
    }


@router.get("/qr/{kind}/{token}.png", summary="QR image for an employee (e), intern (s), room (r), answer option (a) or question (q)")
def qr_image(kind: str, token: str, request: Request, size: int = 10, db: Session = Depends(get_db)):
    if kind == "q":                          # signed, not stored
        if question_codes.read_code(token, now_utc()) is None:
            raise HTTPException(404, "QR code not found.")
        return Response(make_png(qr_url(kind, token, request), box_size=size, level="M"), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=90"})
    model = {"e": Employee, "s": InternProfile, "r": MeetingRoom, "a": AnswerOption}.get(kind)
    if not model:
        raise HTTPException(404, "Unknown QR type.")
    if not db.scalar(select(model.id).where(model.qr_token == token)):
        raise HTTPException(404, "QR code not found.")
    png = make_png(qr_url(kind, token, request), box_size=size, level="Q")
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})
