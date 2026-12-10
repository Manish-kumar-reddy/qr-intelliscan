from __future__ import annotations

import re

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ActivityLog, AIProposal, User
from ..security import get_current_user, require_admin
from ..services import branding
from ..services.ai import generate_structured
from ..services.company import (
    IMAGE_FIELDS, LIST_FIELDS, SECTIONS, TEXT_FIELDS, AICompanyChanges, CompanyOperation, CompanyUpdatePlan,
    ai_changes_validator, apply_operations, company_dict, company_prompt, company_state, get_company, is_web_url,
    persist, public_company, validate_plan,
)
from ..utils import audit, iso_utc, now_utc

router = APIRouter(prefix="/api/company", tags=["Company"])


def _url(v: str | None) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    if not re.match(r"^https?://", v, re.I):
        v = "https://" + v                                   # "aisamrat.com" -> "https://aisamrat.com"
    if not re.match(r"^https?://[^\s<>\"']+\.[^\s<>\"']+$", v, re.I):
        raise ValueError("Enter a full web address, for example https://aisamrat.com")
    return v


class Branch(BaseModel):
    city: str = Field(..., min_length=1, max_length=120)
    label: str | None = Field("", max_length=80)
    address: str | None = Field("", max_length=300)
    maps_url: str | None = Field("", max_length=500)

    @field_validator("maps_url")
    @classmethod
    def _maps(cls, v):
        v = _url(v)
        if v and not is_web_url(v):
            raise ValueError("The directions link must be a Google Maps link.")
        return v


class Hiring(BaseModel):
    role: str = Field(..., min_length=1, max_length=120)
    openings: int | None = Field(None, ge=0, le=10000)      # empty when the number of openings is not published
    notes: str | None = Field("", max_length=300)


class Product(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field("", max_length=600)
    url: str | None = Field(None, max_length=300)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v):
        return _url(v)


class Social(BaseModel):
    platform: str = Field(..., min_length=2, max_length=40)
    url: str = Field(..., min_length=8, max_length=300)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v):
        return _url(v)


class CompanyIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    legal_name: str | None = Field(None, max_length=200)
    tagline: str | None = Field(None, max_length=200)
    description: str | None = Field(None, max_length=4000)
    mission: str | None = Field(None, max_length=1500)
    vision: str | None = Field(None, max_length=1500)
    website: str | None = Field(None, max_length=200)
    careers_url: str | None = Field(None, max_length=300)
    contact_email: str | None = Field(None, max_length=160)
    contact_phone: str | None = Field(None, max_length=40)
    headquarters: str | None = Field(None, max_length=300)
    reported_headcount: int | None = Field(None, ge=0, le=10_000_000)
    show_headcount_public: bool = False
    public_sections: dict[str, bool] = Field(default_factory=dict)
    branches: list[Branch] = Field(default_factory=list, max_length=200)
    services: list[str] = Field(default_factory=list, max_length=200)
    hiring: list[Hiring] = Field(default_factory=list, max_length=200)
    products: list[Product] = Field(default_factory=list, max_length=100)
    social_links: list[Social] = Field(default_factory=list, max_length=20)

    @field_validator("website", "careers_url")
    @classmethod
    def _check_urls(cls, v):
        return _url(v)

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v):
        v = (v or "").strip()
        if v and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("Enter a valid e-mail address.")
        return v or None

    @field_validator("public_sections")
    @classmethod
    def _sections(cls, v):
        unknown = set(v) - set(SECTIONS)
        if unknown:
            raise ValueError(f"Unknown section(s): {', '.join(sorted(unknown))}")
        return v

    def state(self) -> dict:
        d = self.model_dump()
        d["services"] = list(dict.fromkeys(x.strip() for x in d["services"] if x.strip()))
        return d


class InstructionIn(BaseModel):
    instruction: str = Field(..., min_length=3, max_length=1000)


class ApplyIn(BaseModel):
    operations: list[CompanyOperation] | None = None  # admin-edited operations (optional)


def proposal_out(db: Session, p: AIProposal) -> dict:
    current = company_dict(db)
    after, changes, warnings = apply_operations(current, p.payload["operations"])
    return {
        "id": p.id, "instruction": p.instruction, "summary": p.payload.get("summary"),
        "operations": p.payload["operations"], "status": p.status, "provider": p.provider, "model": p.model,
        "before": current, "after": after, "changes": changes, "warnings": warnings,
        "created_at": iso_utc(p.created_at), "decided_at": iso_utc(p.decided_at),
        "created_by": p.created_by,
    }


@router.get("", summary="Company information")
def get_info(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return company_dict(db)


def diff(before: dict, after: dict) -> dict:
    """{field: {before, after}} for every editable field that changed (kept in the audit log)."""
    keys = (*TEXT_FIELDS, *LIST_FIELDS, *IMAGE_FIELDS, "reported_headcount", "show_headcount_public",
            "public_sections")
    return {k: {"before": before.get(k), "after": after.get(k)} for k in keys if before.get(k) != after.get(k)}


@router.put("", summary="Update company information manually")
def update_info(body: CompanyIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = get_company(db)
    before = company_state(c)
    persist(c, body.state())
    changes = diff(before, company_state(c))
    if changes:
        audit(db, admin, "company.updated", f"Updated company information ({', '.join(changes)})"[:300],
              entity_type="company", entity_id=1, details={"changes": changes}, request=request)
    db.commit()
    return company_dict(db)


@router.post("/preview", summary="Public QR profile preview of unsaved company information (nothing is saved)")
def preview(body: CompanyIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    return public_company({**company_dict(db), **body.state()})


@router.get("/public-view", summary="The company exactly as the public QR profile shows it now")
def public_view(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return public_company(company_dict(db))


@router.get("/history", summary="Audit history of company information changes")
def history(limit: int = 50, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(ActivityLog).where(ActivityLog.action.like("company.%"))
                      .order_by(ActivityLog.id.desc()).limit(max(1, min(limit, 200))))
    return [{"id": r.id, "action": r.action, "summary": r.summary, "created_at": iso_utc(r.created_at),
             "actor": r.actor.full_name if r.actor else None,
             "changes": (r.details or {}).get("changes")} for r in rows]


# --------------------------------------------------------------------------- branding images
SLOT_FIELD = {"logo": "logo_path", "logo-dark": "logo_dark_path", "icon": "icon_path"}
SLOT_LABEL = {"logo": "logo (light backgrounds)", "logo-dark": "logo (dark backgrounds)", "icon": "square icon"}
BUILTIN_DEFAULT = {"logo": "builtin:ai-samrat-logo.png", "logo-dark": "builtin:ai-samrat-logo-white.png",
                   "icon": "builtin:ai-samrat-icon.png"}


def _slot(slot: str) -> str:
    if slot not in SLOT_FIELD:
        raise HTTPException(404, "Unknown logo slot. Use logo, logo-dark or icon.")
    return SLOT_FIELD[slot]


def _set_image(db: Session, admin: User, request: Request, slot: str, value: str | None, verb: str) -> dict:
    field = _slot(slot)
    c = get_company(db)
    old = getattr(c, field)
    setattr(c, field, value)
    c.updated_at = now_utc()
    audit(db, admin, "company.logo", f"{verb} the company {SLOT_LABEL[slot]}", entity_type="company", entity_id=1,
          details={"changes": {field: {"before": old, "after": value}}}, request=request)
    db.commit()
    if old != value:
        branding.delete_upload(old)                    # only uploaded files are deleted, never bundled ones
    return company_dict(db)


@router.post("/branding/{slot}", summary="Upload a company logo or icon (PNG, JPG or WebP; validated)")
async def upload_logo(slot: str, request: Request, file: UploadFile = File(...), admin: User = Depends(require_admin),
                      db: Session = Depends(get_db)):
    _slot(slot)
    rel = branding.save_upload(branding.clean_logo(await file.read(branding.MAX_BYTES + 1)))
    try:
        return _set_image(db, admin, request, slot, rel, "Uploaded")
    except Exception:
        branding.delete_upload(rel)
        raise


@router.delete("/branding/{slot}", summary="Remove a company logo (the company name is shown instead)")
def remove_logo(slot: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _set_image(db, admin, request, slot, None, "Removed")


@router.post("/branding/{slot}/builtin", summary="Use the official logo bundled with the application")
def builtin_logo(slot: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    _slot(slot)
    ref = BUILTIN_DEFAULT[slot]
    if not branding.resolve(ref):
        raise HTTPException(404, "No bundled logo is available for this slot.")
    return _set_image(db, admin, request, slot, ref, "Restored the bundled")


@router.post("/ai/propose", summary="AI: turn a natural-language instruction into a change preview")
def propose(body: InstructionIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    state = company_dict(db)
    result = generate_structured(company_prompt(state, body.instruction), AICompanyChanges,
                                 temperature=0.1, validator=ai_changes_validator(body.instruction),
                                 max_attempts=3, sensitivity="private")   # company records stay on the local AI
    plan: CompanyUpdatePlan = result.data.to_plan()
    p = AIProposal(kind="company_update", instruction=body.instruction,
                   payload={"summary": plan.summary,
                            "operations": [o.model_dump(exclude_none=True) for o in plan.operations]},
                   provider=result.provider, model=result.model, created_by=admin.id)
    db.add(p)
    db.flush()
    audit(db, admin, "ai.company_proposal", f"AI proposed company update: {plan.summary}", entity_type="ai_proposal",
          entity_id=p.id, details={"instruction": body.instruction}, request=request)
    db.commit()
    out = proposal_out(db, p)
    out["latency_ms"] = result.latency_ms
    return out


@router.get("/ai/proposals", summary="AI proposal history")
def proposals(status: str | None = None, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(AIProposal).order_by(AIProposal.id.desc()).limit(50)
    if status:
        stmt = stmt.where(AIProposal.status == status)
    return [proposal_out(db, p) for p in db.scalars(stmt)]


def _pending(db: Session, pid: int) -> AIProposal:
    p = db.get(AIProposal, pid)
    if not p:
        raise HTTPException(404, "Proposal not found.")
    if p.status != "pending":
        raise HTTPException(409, f"This proposal was already {p.status}.")
    return p


@router.post("/ai/proposals/{pid}/apply", summary="Approve and apply an AI proposal")
def apply(pid: int, request: Request, body: ApplyIn | None = None, admin: User = Depends(require_admin),
          db: Session = Depends(get_db)):
    p = _pending(db, pid)
    if body and body.operations is not None:
        plan = CompanyUpdatePlan(summary=p.payload.get("summary", "Edited"), operations=body.operations)
        try:
            validate_plan(plan)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        p.payload = {**p.payload, "operations": [o.model_dump(exclude_none=True) for o in plan.operations],
                     "edited": True}
    after, changes, _ = apply_operations(company_dict(db), p.payload["operations"])
    persist(get_company(db), after)
    p.status, p.decided_at = "applied", now_utc()
    audit(db, admin, "company.ai_applied", f"Approved AI company update: {p.payload.get('summary')}",
          entity_type="ai_proposal", entity_id=p.id, details={"changes": changes}, request=request)
    db.commit()
    return {"ok": True, "changes": changes, "company": company_dict(db)}


@router.post("/ai/proposals/{pid}/reject", summary="Reject an AI proposal")
def reject(pid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    p = _pending(db, pid)
    p.status, p.decided_at = "rejected", now_utc()
    audit(db, admin, "company.ai_rejected", f"Rejected AI company update: {p.payload.get('summary')}",
          entity_type="ai_proposal", entity_id=p.id, request=request)
    db.commit()
    return {"ok": True}
