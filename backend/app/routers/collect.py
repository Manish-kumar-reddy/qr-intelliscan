"""Collect & Share Details (bulk onboarding).

Administrators create a form for employees *or* interns, share its link / QR (built-in form or a Google Form),
review what arrives and approve it. Only approval creates accounts and QR identities; the role always comes
from the form's audience, never from the respondent.

Public endpoints (no sign-in) expose only the form's questions and accept a submission. They never return
anybody's submitted details.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, BeforeValidator, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from ..database import get_db
from ..models import CollectionForm, Employee, FormSubmission, PhotoRequest, InternProfile, User, new_token
from ..security import hash_password, require_admin
from ..services import collect as col
from ..services import employee_import as imp
from ..services import google_sheets as gs
from ..services import photos
from ..services.uploads import delete_upload, upload_url
from ..services.company import company_dict, public_company, get_company
from ..services.id_cards import card_logo, card_site, cards_zip, qr_zip
from ..services.qr import make_png
from ..utils import audit, iso_utc, legacy_term, now_utc, parse_to_utc, public_base_url, qr_url
from .employee_import import XLSX, _file

router = APIRouter(prefix="/api/collect", tags=["Collect & share"])
public_router = APIRouter(prefix="/api/public", tags=["Public"])
log = logging.getLogger("qr_intelliscan.collect")
_submit_lock = threading.Lock()
Audience = Annotated[Literal["employee", "intern"], BeforeValidator(legacy_term)]
AUDIENCE_LABEL = {"employee": "Employees", "intern": "Interns"}


# --------------------------------------------------------------------------- helpers
def form_link(form: CollectionForm, request: Request | None) -> str:
    return f"{public_base_url(request)}/f/{form.token}"


def form_out(db: Session, form: CollectionForm, request: Request | None) -> dict:
    c = col.counts(db, form.id)
    is_open, reason = col.form_state(form, c["received"], now_utc())
    return {"id": form.id, "audience": form.audience, "title": form.title, "description": form.description,
            "status": form.status, "accepting": is_open, "closed_reason": reason,
            "field_config": col.field_config(form.audience, form.field_config),
            "deadline": iso_utc(form.deadline), "max_responses": form.max_responses,
            "google_form_url": form.google_form_url, "google_sheet_url": form.google_sheet_url,
            "link": form_link(form, request), "revocations": form.revocations,
            "created_at": iso_utc(form.created_at), "closed_at": iso_utc(form.closed_at), "counts": c}


def sub_out(s: FormSubmission) -> dict:
    return {"id": s.id, "reference": s.reference, "status": s.status, "source": s.source, "values": s.values or {},
            "errors": s.errors or [], "duplicates": s.duplicates or [], "submitted_at": iso_utc(s.submitted_at),
            "reviewed_at": iso_utc(s.reviewed_at), "reviewed_by": s.reviewer.full_name if s.reviewer else None,
            "review_note": s.review_note, "user_id": s.user_id, "employee_id": s.employee_id,
            "intern_id": s.intern_id, "has_photo": bool(s.photo_path), "photo_public": s.photo_public,
            "profile_photo_url": _profile_photo_url(s)}


def _profile_target(db: Session, s: FormSubmission):
    """The employee or intern record an approved submission created (or linked)."""
    if s.employee_id:
        return db.get(Employee, s.employee_id)
    if s.intern_id:
        return db.get(InternProfile, s.intern_id)
    return None


def _profile_photo_url(s: FormSubmission) -> str | None:
    db = object_session(s)
    t = _profile_target(db, s) if db is not None and s.status == "approved" else None
    return upload_url(t.photo_path) if t is not None else None


def _photo_state(s: FormSubmission) -> str:
    if s.photo_path:
        return "Yes"
    return "" if s.status == "approved" else "No"          # an approved photo lives on the profile now


def _form(db: Session, fid: int) -> CollectionForm:
    f = db.get(CollectionForm, fid)
    if not f:
        raise HTTPException(404, "Form not found.")
    return f


def _sub(db: Session, sid: int) -> FormSubmission:
    s = db.get(FormSubmission, sid)
    if not s:
        raise HTTPException(404, "Submission not found.")
    return s


def _bad(exc: ValueError):
    raise HTTPException(422, {"reason": "invalid", "message": str(exc)})


# --------------------------------------------------------------------------- reference data & templates
@router.get("/fields", summary="Fields per audience and Google connection status")
def fields(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {"audiences": {a: [{"key": f.key, "label": f.label, "locked": f.locked, "default": f.default,
                               "type": f.kind, "help": f.help,
                               "options": list(imp.BLOOD_GROUPS) if f.key == "blood_group" else None}
                              for f in col.all_fields(a)] for a in col.FIELDS},
            "branches": col.office_locations(db),
            "photo": {"max_bytes": photos.MAX_BYTES, "types": ["image/jpeg", "image/png", "image/webp"]},
            "google": {"configured": gs.status().get("configured", False)}}


def _template(audience: str, fmt: str) -> Response:
    heads, instructions = col.template(audience)
    name = f"{audience}-details-template"
    if fmt == "csv":
        return _file(imp.to_csv(heads, []), f"{name}.csv", "text/csv")
    content = imp.to_xlsx([(AUDIENCE_LABEL[audience], heads, []),
                           ("Instructions", ["Column", "Required", "Format / rules", "Also recognised as"],
                            instructions)],
                          widths={AUDIENCE_LABEL[audience]: [24] * len(heads), "Instructions": [22, 12, 70, 50]})
    return _file(content, f"{name}.xlsx", XLSX)


@router.get("/templates/{audience}.{fmt}", summary="Blank template for employees or interns (CSV / Excel)")
def template(audience: Audience, fmt: Literal["csv", "xlsx"], _: User = Depends(require_admin)):
    return _template(audience, fmt)


@public_router.get("/templates/{audience}.{fmt}", summary="Blank template (no data) - safe to share")
def public_template(audience: Audience, fmt: Literal["csv", "xlsx"]):
    return _template(audience, fmt)


# --------------------------------------------------------------------------- forms
class FormIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    description: str | None = Field(None, max_length=2000)
    field_config: dict[str, Literal["required", "optional", "hidden"]] = Field(default_factory=dict)
    deadline: str | None = Field(None, max_length=40)
    max_responses: int | None = Field(None, ge=1, le=col.MAX_PER_FORM)
    google_form_url: str | None = Field(None, max_length=500)
    google_sheet_url: str | None = Field(None, max_length=500)

    @field_validator("google_form_url")
    @classmethod
    def _g(cls, v):
        return col.check_google_form_url(v)

    @field_validator("google_sheet_url")
    @classmethod
    def _s(cls, v):
        return col.check_sheet_url(v)

    @field_validator("title", "description")
    @classmethod
    def _t(cls, v):
        if v is None:
            return v
        v = v.strip()
        if any(ch in v for ch in "<>"):
            raise ValueError("Use plain text without < or >.")
        return v or None


class FormCreate(FormIn):
    audience: Audience


def _deadline(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return parse_to_utc(v)
    except ValueError:
        raise HTTPException(422, "deadline must be an ISO date-time.")


@router.get("/forms", summary="Collection forms (optionally for one audience)")
def list_forms(request: Request, audience: Audience | None = None, _: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    stmt = select(CollectionForm).order_by(CollectionForm.id.desc())
    if audience:
        stmt = stmt.where(CollectionForm.audience == audience)
    return [form_out(db, f, request) for f in db.scalars(stmt)]


@router.post("/forms", status_code=201, summary="Create a collection form (the audience decides the account role)")
def create_form(body: FormCreate, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    f = CollectionForm(audience=body.audience, title=body.title, description=body.description,
                       field_config=col.field_config(body.audience, body.field_config),
                       deadline=_deadline(body.deadline), max_responses=body.max_responses,
                       google_form_url=body.google_form_url, google_sheet_url=body.google_sheet_url,
                       created_by=admin.id)
    db.add(f)
    db.flush()
    audit(db, admin, "collect.form_created", f"Created {body.audience} details form #{f.id} “{f.title}”",
          entity_type="collection_form", entity_id=f.id, request=request)
    db.commit()
    return form_out(db, f, request)


@router.get("/forms/{fid}", summary="One form with its counts and share link")
def get_form(fid: int, request: Request, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    return form_out(db, _form(db, fid), request)


@router.put("/forms/{fid}", summary="Update title, required fields, deadline, limit and Google links")
def update_form(fid: int, body: FormIn, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    f = _form(db, fid)
    f.title, f.description = body.title, body.description
    f.field_config = col.field_config(f.audience, body.field_config)
    f.deadline = _deadline(body.deadline)
    f.max_responses = body.max_responses
    f.google_form_url, f.google_sheet_url = body.google_form_url, body.google_sheet_url
    audit(db, admin, "collect.form_updated", f"Updated details form #{f.id}", entity_type="collection_form",
          entity_id=f.id, request=request)
    db.commit()
    return form_out(db, f, request)


def _form_action(fid: int, action: str, request: Request, admin: User, db: Session) -> dict:
    f = _form(db, fid)
    if action == "close":
        f.status, f.closed_at = "closed", now_utc()
        msg = f"Closed details form #{f.id}"
    elif action == "reopen":
        f.status, f.closed_at = "open", None
        msg = f"Reopened details form #{f.id}"
    else:
        f.token = new_token()                     # the old link stops working immediately
        f.revocations = (f.revocations or 0) + 1
        msg = f"Revoked the link of details form #{f.id} (a new link was issued)"
    audit(db, admin, f"collect.form_{action}", msg, entity_type="collection_form", entity_id=f.id, request=request)
    db.commit()
    return form_out(db, f, request)


@router.post("/forms/{fid}/close", summary="Stop accepting submissions")
def close_form(fid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _form_action(fid, "close", request, admin, db)


@router.post("/forms/{fid}/reopen", summary="Accept submissions again")
def reopen_form(fid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _form_action(fid, "reopen", request, admin, db)


@router.post("/forms/{fid}/revoke", summary="Revoke the shared link and issue a new one")
def revoke_form(fid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _form_action(fid, "revoke", request, admin, db)


@router.delete("/forms/{fid}", status_code=204, summary="Delete a form and all its submissions (accounts stay)")
def delete_form(fid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = _form(db, fid)
    n = len(f.submissions)
    for sub in f.submissions:                                 # submitted photos go with the submitted details
        photos.delete(sub.photo_path, private=True)
    db.delete(f)
    audit(db, admin, "collect.form_deleted", f"Deleted details form #{fid} and its {n} submission(s)",
          entity_type="collection_form", entity_id=fid, request=request)
    db.commit()


@router.get("/forms/{fid}/qr.png", summary="QR code for the built-in form link or the Google Form link")
def form_qr(fid: int, request: Request, target: Literal["builtin", "google"] = "builtin",
            size: int = Query(12, ge=4, le=30), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = _form(db, fid)
    url = form_link(f, request) if target == "builtin" else f.google_form_url
    if not url:
        raise HTTPException(404, "This form has no Google Form link.")
    return Response(make_png(url, box_size=size, border=3, level="Q"), media_type="image/png",
                    headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------------------- submissions (admin)
Status = Literal["pending", "approved", "rejected"]


def _subs(db: Session, f: CollectionForm, status: str | None) -> list[FormSubmission]:
    stmt = select(FormSubmission).where(FormSubmission.form_id == f.id).order_by(FormSubmission.id.desc())
    if status:
        stmt = stmt.where(FormSubmission.status == status)
    return list(db.scalars(stmt))


@router.get("/forms/{fid}/submissions", summary="Submissions of a form (private: administrators only)")
def list_submissions(fid: int, status: Status | None = None, _: User = Depends(require_admin),
                     db: Session = Depends(get_db)):
    return [sub_out(s) for s in _subs(db, _form(db, fid), status)]


STATUS_LABEL = {"pending": "Pending", "approved": "Approved", "rejected": "Rejected"}


@router.get("/forms/{fid}/submissions.{fmt}", summary="Export submissions (CSV / Excel, formula-safe)")
def export_submissions(fid: int, fmt: Literal["csv", "xlsx"], request: Request, status: Status | None = None,
                       admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = _form(db, fid)
    specs = col.FIELDS[f.audience]
    head = ["Reference", "Status", "Submitted (UTC)", "Source"] + [s.label for s in specs] + [
        "Photo", "Duplicate warnings", "Problems", "Review note"]
    rows = [[s.reference, STATUS_LABEL[s.status], iso_utc(s.submitted_at), s.source]
            + [(s.values or {}).get(sp.key) or "" for sp in specs]
            + [_photo_state(s)]
            + ["; ".join(d["message"] for d in s.duplicates or []), "; ".join(e["message"] for e in s.errors or []),
               s.review_note or ""] for s in _subs(db, f, status)]
    audit(db, admin, "collect.exported", f"Exported {len(rows)} submission(s) of details form #{f.id} ({fmt})",
          entity_type="collection_form", entity_id=f.id, request=request)
    db.commit()
    name = f"details-form-{f.id}-{status or 'all'}"
    if fmt == "csv":
        return _file(imp.to_csv(head, rows), f"{name}.csv", "text/csv")
    return _file(imp.to_xlsx([("Submissions", head, rows)], widths={"Submissions": [12, 10, 21, 10] + [22] * len(specs)
                                                                    + [12, 40, 40, 30]}), f"{name}.xlsx", XLSX)


class EditIn(BaseModel):
    values: dict[str, str] = Field(..., max_length=20)


@router.patch("/submissions/{sid}", summary="Correct a pending submission before approval")
def edit_submission(sid: int, body: EditIn, request: Request, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status != "pending":
        raise HTTPException(409, "Only pending submissions can be edited.")
    form = s.form
    merged = {**(s.values or {}), **{k: v for k, v in body.values.items() if k in col.SPEC[form.audience]}}
    s.values, s.errors = col.evaluate(form, merged, bool(s.photo_path))
    old = list(s.duplicates or [])
    s.duplicates = col.find_duplicates(db, form.audience, s.values, exclude_id=s.id)
    db.flush()
    col.refresh_related(db, FormSubmission(duplicates=old + s.duplicates))
    audit(db, admin, "collect.submission_edited", f"Edited submission {s.reference}", entity_type="form_submission",
          entity_id=s.id, request=request)
    db.commit()
    return sub_out(s)


@router.post("/submissions/{sid}/recheck", summary="Run the duplicate and validity checks again")
def recheck(sid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status == "pending":
        form = s.form
        s.values, s.errors = col.evaluate(form, s.values or {}, bool(s.photo_path))
        s.duplicates = col.find_duplicates(db, form.audience, s.values, exclude_id=s.id)
        db.commit()
    return sub_out(s)


@router.get("/submissions/{sid}/photo", summary="A pending submission's photo (private; administrators only)")
def submission_photo(sid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if not s.photo_path:
        raise HTTPException(404, "This submission has no photo.")
    return Response(photos.read_private(s.photo_path), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store"})


def _recheck_after_photo(db: Session, s: FormSubmission) -> None:
    s.values, s.errors = col.evaluate(s.form, s.values or {}, bool(s.photo_path))


@router.post("/submissions/{sid}/photo", summary="Add or replace the photo of a pending submission")
async def replace_submission_photo(sid: int, request: Request, file: UploadFile = File(...),
                                   admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status != "pending":
        raise HTTPException(409, "Only pending submissions can be changed. Change an approved person's photo on "
                                 "their profile.")
    rel = photos.save_private(await file.read(photos.MAX_BYTES + 1))
    old, s.photo_path = s.photo_path, rel
    _recheck_after_photo(db, s)
    audit(db, admin, "collect.photo_replaced", f"Replaced the photo of submission {s.reference}",
          entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    photos.delete(old, private=True)
    return sub_out(s)


@router.delete("/submissions/{sid}/photo", summary="Remove the photo of a pending submission")
def remove_submission_photo(sid: int, request: Request, admin: User = Depends(require_admin),
                            db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status != "pending":
        raise HTTPException(409, "Only pending submissions can be changed.")
    old, s.photo_path = s.photo_path, None
    _recheck_after_photo(db, s)
    audit(db, admin, "collect.photo_removed", f"Removed the photo of submission {s.reference}",
          entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    photos.delete(old, private=True)
    return sub_out(s)


def _approved_target(db: Session, sid: int):
    s = _sub(db, sid)
    t = _profile_target(db, s) if s.status == "approved" else None
    if t is None:
        raise HTTPException(409, "Only approved people have a profile photo. Change a pending photo on the submission.")
    return s, t


@router.post("/submissions/{sid}/profile-photo",
             summary="Replace the photo on an approved person's profile and ID card (QR code and ID unchanged)")
async def replace_profile_photo(sid: int, request: Request, file: UploadFile = File(...),
                                admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s, t = _approved_target(db, sid)
    rel = photos.save(photos.clean(await file.read(photos.MAX_BYTES + 1)),
                      "employees" if isinstance(t, Employee) else "interns", private=False)
    old, t.photo_path = t.photo_path, rel
    audit(db, admin, "collect.profile_photo_replaced", f"Replaced the profile photo of {t.full_name}",
          entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    delete_upload(old)
    return sub_out(s)


@router.delete("/submissions/{sid}/profile-photo", summary="Remove the photo from an approved person's profile")
def remove_profile_photo(sid: int, request: Request, admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    s, t = _approved_target(db, sid)
    old, t.photo_path = t.photo_path, None
    if old:
        audit(db, admin, "collect.profile_photo_removed", f"Removed the profile photo of {t.full_name}",
              entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    delete_upload(old)
    return sub_out(s)


class PhotoVisibilityIn(BaseModel):
    public: bool


@router.post("/submissions/{sid}/photo-visibility",
             summary="Show or hide the photo on the public QR verification page (pending or approved)")
def photo_visibility(sid: int, body: PhotoVisibilityIn, request: Request, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)):
    s = _sub(db, sid)
    s.photo_public = body.public
    if s.employee_id and (e := db.get(Employee, s.employee_id)):
        e.show_photo_public = body.public
    if s.intern_id and (p := db.get(InternProfile, s.intern_id)):
        p.show_photo_public = body.public
    audit(db, admin, "collect.photo_visibility", f"Photo {'shown' if body.public else 'hidden'} on the public page "
          f"for submission {s.reference}", entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    return sub_out(s)


# --------------------------------------------------------------------------- employee photo update requests
def request_out(r: PhotoRequest) -> dict:
    e = r.employee
    return {"id": r.id, "status": r.status, "note": r.note, "created_at": iso_utc(r.created_at),
            "reviewed_at": iso_utc(r.reviewed_at), "employee_id": e.id, "employee_code": e.employee_code,
            "full_name": e.full_name, "department": e.department, "current_photo_url": upload_url(e.photo_path),
            "has_photo": bool(r.photo_path)}


@router.get("/photo-requests", summary="Employees' profile photo update requests")
def photo_requests(status: Literal["pending", "approved", "rejected", "cancelled"] | None = "pending",
                   _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(PhotoRequest).order_by(PhotoRequest.id.desc()).limit(200)
    if status:
        stmt = stmt.where(PhotoRequest.status == status)
    return [request_out(r) for r in db.scalars(stmt)]


def _req(db: Session, rid: int) -> PhotoRequest:
    r = db.get(PhotoRequest, rid)
    if not r:
        raise HTTPException(404, "Request not found.")
    return r


@router.get("/photo-requests/{rid}/photo", summary="The requested photo (private)")
def photo_request_photo(rid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    r = _req(db, rid)
    if not r.photo_path:
        raise HTTPException(404, "No photo.")
    return Response(photos.read_private(r.photo_path), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store"})


class DecisionIn(BaseModel):
    note: str | None = Field(None, max_length=300)


@router.post("/photo-requests/{rid}/approve", summary="Use the requested photo (the QR code stays the same)")
def approve_photo_request(rid: int, request: Request, admin: User = Depends(require_admin),
                          db: Session = Depends(get_db)):
    r = _req(db, rid)
    if r.status != "pending" or not r.photo_path:
        raise HTTPException(409, f"This request is already {r.status}.")
    e = r.employee
    old_public, private = e.photo_path, r.photo_path
    e.photo_path = photos.publish(private, "employees")       # qr_token and employee_code are untouched
    r.status, r.reviewed_by, r.reviewed_at, r.photo_path = "approved", admin.id, now_utc(), None
    audit(db, admin, "employee.photo_request_approved", f"Approved a new profile photo for {e.employee_code}",
          entity_type="employee", entity_id=e.id, request=request)
    db.commit()
    photos.delete(private, private=True)
    delete_upload(old_public)
    return request_out(r)


@router.post("/photo-requests/{rid}/reject", summary="Keep the current photo")
def reject_photo_request(rid: int, body: DecisionIn, request: Request, admin: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    r = _req(db, rid)
    if r.status != "pending":
        raise HTTPException(409, f"This request is already {r.status}.")
    private = r.photo_path
    r.status, r.reviewed_by, r.reviewed_at, r.photo_path = "rejected", admin.id, now_utc(), None
    r.note = (body.note or "").strip() or None
    audit(db, admin, "employee.photo_request_rejected", f"Rejected a profile photo request of "
          f"{r.employee.employee_code}", entity_type="employee", entity_id=r.employee_id, request=request)
    db.commit()
    photos.delete(private, private=True)
    return request_out(r)


class ApproveIn(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=500)


@router.post("/forms/{fid}/approve", summary="Approve submissions: creates accounts + QR identities (role from "
                                             "the form's audience), then queues the welcome e-mails.")
def approve(fid: int, body: ApproveIn, request: Request, background: BackgroundTasks,
            admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = _form(db, fid)
    subs = list(db.scalars(select(FormSubmission).where(FormSubmission.form_id == f.id,
                                                        FormSubmission.id.in_(body.ids))))
    if not subs:
        raise HTTPException(404, "No matching submissions in this form.")
    if not imp.commit_lock.acquire(timeout=120):
        raise HTTPException(409, "Another import or approval is running. Try again in a moment.")
    try:
        try:
            cleanup: list[str] = []
            results = col.approve(db, subs, admin, cleanup)
        except Exception:
            db.rollback()
            log.exception("Approval failed; rolled back")
            raise HTTPException(500, "The approval failed and was rolled back - nothing was created.")
        approved = [r for r in results if r["status"] == "approved"]
        audit(db, admin, "collect.approved",
              f"Approved {len(approved)} of {len(subs)} submission(s) in {f.audience} details form #{f.id}",
              entity_type="collection_form", entity_id=f.id,
              details={"approved": [r["reference"] for r in approved],
                       "blocked": [r["reference"] for r in results if r["status"] == "blocked"]}, request=request)
        db.commit()
        for rel in cleanup:                      # private copies of photos now on the approved profiles
            photos.delete(rel, private=True)
    finally:
        imp.commit_lock.release()
    # Delivery is separate from approval: the accounts above are already committed, whatever happens next.
    delivery_info = _auto_deliver(db, approved, admin, request, background)
    return {"results": results, "approved": len(approved), "audience": f.audience,
            "credentials_once": any("temp_password" in r for r in approved), "delivery": delivery_info,
            "form": form_out(db, f, request)}


def _auto_deliver(db: Session, approved: list[dict], admin: User, request: Request,
                  background: BackgroundTasks) -> dict:
    from ..services import delivery, mailer
    from ..services import onboarding_settings as ons
    info = {"auto": bool(ons.get(db)["auto_email"]), "queued": 0, "skipped": [], "mail": mailer.status()}
    if not info["auto"] or not approved:
        return info
    ids = []
    for r in approved:
        try:
            u = db.get(User, r["user_id"])
            d = delivery.queue(db, u, kind="auto", requested_by=admin, submission_id=r["submission_id"])
            ids.append(d.id)
            r["delivery"] = {"id": d.id, "status": "pending"}
        except HTTPException as exc:
            msg = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
            info["skipped"].append({"reference": r["reference"], "message": msg})
        except Exception:                       # delivery must never undo or fail an approval
            log.exception("Could not queue the welcome e-mail for %s", r.get("reference"))
            db.rollback()
    try:
        db.commit()
    except Exception:
        db.rollback()
        log.exception("Could not save queued deliveries")
        return info
    info["queued"] = len(ids)
    if ids:
        background.add_task(delivery.process_in_background, ids, public_base_url(request))
    return info


class RejectIn(BaseModel):
    note: str | None = Field(None, max_length=300)


@router.post("/submissions/{sid}/reject", summary="Reject a pending submission (nothing is created)")
def reject(sid: int, body: RejectIn, request: Request, admin: User = Depends(require_admin),
           db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status != "pending":
        raise HTTPException(409, f"This submission is already {s.status}.")
    s.status, s.review_note, s.reviewed_by, s.reviewed_at = "rejected", (body.note or "").strip() or None, admin.id, now_utc()
    db.flush()
    col.refresh_related(db, s)
    audit(db, admin, "collect.rejected", f"Rejected submission {s.reference}", entity_type="form_submission",
          entity_id=s.id, request=request)
    db.commit()
    return sub_out(s)


@router.post("/submissions/{sid}/restore", summary="Move a rejected submission back to pending")
def restore(sid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = _sub(db, sid)
    if s.status != "rejected":
        raise HTTPException(409, "Only rejected submissions can be restored.")
    s.status, s.review_note, s.reviewed_by, s.reviewed_at = "pending", None, None, None
    s.duplicates = col.find_duplicates(db, s.form.audience, s.values or {}, exclude_id=s.id)
    audit(db, admin, "collect.restored", f"Restored submission {s.reference} to pending",
          entity_type="form_submission", entity_id=s.id, request=request)
    db.commit()
    return sub_out(s)


@router.post("/submissions/{sid}/temporary-password",
             summary="Issue a new one-time temporary password for an approved submission's account")
def reissue(sid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = _sub(db, sid)
    u = db.get(User, s.user_id) if s.user_id else None
    if s.status != "approved" or not u:
        raise HTTPException(404, "This submission has no account.")
    if u.id == admin.id or u.role == "admin":
        raise HTTPException(400, "Administrator passwords cannot be reset here.")
    pw = imp.temp_password(u.username, u.email)
    u.password_hash = hash_password(pw)
    u.must_change_password = True
    u.temp_password_expires_at = now_utc() + timedelta(days=imp.TEMP_PASSWORD_DAYS)
    u.password_changed_at = now_utc()
    from ..services import activation as _act
    _act.revoke_except(db, u.id)                          # outstanding activation links stop working
    audit(db, admin, "collect.temp_password_issued", f"Issued a temporary password for {u.username}",
          entity_type="user", entity_id=u.id, request=request)
    db.commit()
    code = None
    if s.employee_id and u.employee:
        code = u.employee.employee_code
    elif s.intern_id:
        p = db.get(InternProfile, s.intern_id)
        code = p.intern_code if p else None
    return {"username": u.username, "temp_password": pw, "full_name": u.full_name, "code": code,
            "role": u.role, "expires_at": iso_utc(u.temp_password_expires_at)}


# --------------------------------------------------------------------------- bring in filled templates / Google Form
def _ingest(db: Session, f: CollectionForm, columns: list[str], rows: list[list[str]], prefix: str,
            source: str) -> dict:
    pairs, missing = col.rows_to_raw(f.audience, columns, rows)
    if missing:
        raise HTTPException(422, {"reason": "missing_columns", "message": "These required columns were not found: "
                                  + ", ".join(missing) + ". Use the template's column names."})
    seen = set(db.scalars(select(FormSubmission.source_ref).where(FormSubmission.form_id == f.id,
                                                                  FormSubmission.source_ref.is_not(None))))
    added = skipped = 0
    for row, raw in pairs:
        ref = col.row_ref(prefix, row)
        if ref in seen:
            skipped += 1
            continue
        seen.add(ref)
        col.add_submission(db, f, raw, source=source, source_ref=ref)
        added += 1
    return {"added": added, "already_imported": skipped, "rows": len(rows)}


@router.post("/forms/{fid}/upload", summary="Add filled CSV / Excel templates as pending submissions")
async def upload(fid: int, request: Request, file: UploadFile = File(...), admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    f = _form(db, fid)
    raw = await file.read(imp.MAX_BYTES + 1)
    try:
        parsed = imp.parse_upload(file.filename or "", raw)
    except imp.ImportFileError as exc:
        raise HTTPException(422, {"reason": "bad_file", "message": str(exc)})
    out = _ingest(db, f, parsed["columns"], parsed["rows"], "file", "file")
    audit(db, admin, "collect.file_added", f"Added {out['added']} row(s) from a file to details form #{f.id}",
          entity_type="collection_form", entity_id=f.id, request=request)
    db.commit()
    return {**out, "form": form_out(db, f, request)}


class SyncIn(BaseModel):
    url: str | None = Field(None, max_length=500)


@router.post("/forms/{fid}/google-sync", summary="Read new Google Form responses (from the linked sheet)")
def google_sync(fid: int, body: SyncIn, request: Request, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    f = _form(db, fid)
    try:
        url = col.check_sheet_url(body.url) or f.google_sheet_url
    except ValueError as exc:
        _bad(exc)
    if not url:
        raise HTTPException(422, "Add the link of the Google Sheet that receives this form's responses.")
    try:
        meta = gs.worksheets(url)
        names = [s["title"] for s in meta["sheets"]]
        if not names:
            raise gs.SheetsError("The spreadsheet has no worksheets.", 422)
        cols, rows = imp._table(gs.values(url, names[0]))
    except gs.SheetsError as exc:
        raise HTTPException(exc.status_code, {"reason": "google_sheets", "message": exc.message})
    except imp.ImportFileError as exc:
        raise HTTPException(422, {"reason": "bad_file", "message": str(exc)})
    f.google_sheet_url = url
    out = _ingest(db, f, cols, rows, "gsheet", "google_form")
    audit(db, admin, "collect.google_synced", f"Read {out['added']} new Google Form response(s) into details "
                                              f"form #{f.id}", entity_type="collection_form", entity_id=f.id,
          request=request)
    db.commit()
    return {**out, "sheet": f"{meta['title']} / {names[0]}", "form": form_out(db, f, request)}


# --------------------------------------------------------------------------- QR identities & ID cards
@router.get("/forms/{fid}/exports/{kind}.zip", summary="QR codes or ID cards of the approved people of a form")
def export_ids(fid: int, kind: Literal["qr", "id-cards"], request: Request, ids: str | None = None,
               _: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = _form(db, fid)
    try:
        wanted = [int(x) for x in ids.split(",") if x.strip()] if ids else None
    except ValueError:
        raise HTTPException(422, "ids must be comma-separated numbers.")
    people, k = col.identities(db, f, wanted)
    if not people:
        raise HTTPException(404, "No approved people to export yet.")
    url = lambda p: qr_url(k, p.qr_token, request)  # noqa: E731
    who = f.audience
    if kind == "qr":
        return _file(qr_zip(people, url), f"{who}-qr-codes-form-{f.id}.zip", "application/zip")
    c = get_company(db)
    site = card_site(c.website)
    badge, label = ("EMPLOYEE", "Employee ID") if who == "employee" else ("INTERN", "Intern ID")
    return _file(cards_zip(people, c.name, url, site, badge=badge, id_label=label, logo=card_logo(c),
                           theme="navy" if who == "employee" else "emerald"),
                 f"{who}-id-cards-form-{f.id}.zip", "application/zip")


# --------------------------------------------------------------------------- public
def _public_form(db: Session, token: str) -> CollectionForm:
    f = db.scalar(select(CollectionForm).where(CollectionForm.token == token)) if len(token) <= 64 else None
    if not f:
        raise HTTPException(404, "This form link is not valid or has been revoked. Ask your administrator for "
                                 "the current link.")
    return f


@public_router.get("/forms/{token}", summary="Questions of a shared details form (no submitted data)")
def public_form(token: str, db: Session = Depends(get_db)):
    f = _public_form(db, token)
    received = col.counts(db, f.id)["received"]
    is_open, reason = col.form_state(f, received, now_utc())
    return {"title": f.title, "description": f.description, "audience": f.audience,
            "company": company_dict(db)["name"], "fields": col.visible_fields(f, col.office_locations(db)),
            "photo": {"max_bytes": photos.MAX_BYTES, "types": ["image/jpeg", "image/png", "image/webp"]},
            "accepting": is_open,
            "closed_reason": reason, "deadline": iso_utc(f.deadline)}


class PublicSubmitIn(BaseModel):
    values: dict[str, str] = Field(..., max_length=30)
    website: str | None = Field(None, max_length=200)          # honeypot: people never see or fill it
    photo_public: bool = True                                  # respondent's choice for the public ID page

    @field_validator("values")
    @classmethod
    def _v(cls, v):
        if any(len(k) > 40 or len(x or "") > imp.MAX_CELL for k, x in v.items()):
            raise ValueError("A value is too long.")
        return v


async def _read_submit(request: Request) -> tuple[PublicSubmitIn, bytes | None]:
    """JSON body, or multipart with a `payload` JSON field and an optional `photo` file."""
    ctype = request.headers.get("content-type", "")
    try:
        if ctype.startswith("multipart/form-data"):
            form = await request.form(max_files=1, max_fields=5)
            body = PublicSubmitIn.model_validate_json(str(form.get("payload") or "{}"))
            photo = form.get("photo")
            raw = await photo.read(photos.MAX_BYTES + 1) if photo is not None and hasattr(photo, "read") else None
            return body, (raw or None)
        return PublicSubmitIn.model_validate(await request.json()), None
    except ValidationError as exc:
        msg = exc.errors()[0].get("msg", "Invalid input") if exc.errors() else "Invalid input"
        raise HTTPException(422, {"reason": "invalid", "message": str(msg).removeprefix("Value error, ")})
    except ValueError:
        raise HTTPException(422, {"reason": "invalid", "message": "The form data could not be read."})


@public_router.post("/forms/{token}/submit", status_code=201, summary="Submit details, optionally with a photo "
                    "(JSON, or multipart: payload + photo). Creates no account.")
async def public_submit(token: str, request: Request, db: Session = Depends(get_db)):
    f = _public_form(db, token)
    col.submit_throttle.hit(request, f.id)
    body, raw_photo = await _read_submit(request)
    if body.website:                                           # bot: answer like a success, store nothing
        return {"reference": "R-" + new_token()[:7].upper(), "message": "Thank you. Your details were received."}
    cfg = col.field_config(f.audience, f.field_config)
    photo_jpeg = None
    if raw_photo and cfg.get("photo") != "hidden":
        try:
            photo_jpeg = photos.clean(raw_photo)               # real image check + metadata removal
        except HTTPException as exc:
            raise HTTPException(exc.status_code, {"reason": "invalid", "message": exc.detail,
                                                  "errors": [{"field": "photo", "message": exc.detail}]})
    with _submit_lock:                                         # keeps the response limit exact
        received = col.counts(db, f.id)["received"]
        is_open, reason = col.form_state(f, received, now_utc())
        if not is_open:
            raise HTTPException(410, {"reason": "closed", "message": reason})
        # Only this audience's fields are read; anything else (e.g. "role") is ignored.
        raw = {k: body.values.get(k, "") for k in col.SPEC[f.audience]}
        branches = col.office_locations(db)
        _, errors = col.evaluate(f, raw, photo_jpeg is not None, branches)
        if errors:
            raise HTTPException(422, {"reason": "invalid", "message": "Please correct the highlighted fields.",
                                      "errors": errors})
        rel = photos.save(photo_jpeg, "pending", private=True) if photo_jpeg else None
        try:
            sub = col.add_submission(db, f, raw, photo_path=rel, photo_public=body.photo_public, branches=branches)
            audit(db, None, "collect.submitted", f"New submission {sub.reference} for details form #{f.id}",
                  entity_type="collection_form", entity_id=f.id)   # no personal details, no IP address
            db.commit()
        except Exception:
            db.rollback()
            photos.delete(rel, private=True)
            raise
    return {"reference": sub.reference,
            "message": "Thank you. Your details were received and will be reviewed by an administrator. You will "
                       "receive your sign-in details after approval."}


@public_router.get("/students/{token}", include_in_schema=False)     # pre-rename path (old cached pages)
@public_router.get("/interns/{token}", summary="Public intern identity opened by scanning an intern QR")
def public_intern(token: str, db: Session = Depends(get_db)):
    p = db.scalar(select(InternProfile).where(InternProfile.qr_token == token))
    if not p:
        raise HTTPException(404, "This QR code is not linked to any intern.")
    company = public_company(company_dict(db))
    if not p.user or not p.user.is_active:
        raise HTTPException(410, f"This intern ID is no longer active at {company['name']}.")
    # Only what an ID card shows. E-mail, phone and roll number stay private.
    return {"intern": {"full_name": p.full_name, "intern_code": p.intern_code, "program": p.program or None,
                        "batch": p.batch, "institution": p.institution, "department": p.department,
                        "designation": p.designation,
                        "joined_on": p.joined_on.isoformat() if p.joined_on else None,
                        "end_on": p.end_on.isoformat() if p.end_on else None, "verified": True,
                        "photo_url": upload_url(p.photo_path) if p.show_photo_public else None}, "company": company}
