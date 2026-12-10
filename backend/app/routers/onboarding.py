"""Onboarding delivery and permanent account management: ID formats, welcome e-mails (activation link + ID card
and credential slip PDFs), delivery history, credential slips and temporary passwords. Administrators only.

Passwords are stored only as bcrypt hashes and are never read back. Viewing or downloading account details never
changes a password; a new temporary password or activation link is created only by an explicit action."""
from __future__ import annotations

import base64
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import CollectionForm, CredentialDelivery, FormSubmission, User
from ..security import require_admin
from ..services import activation, delivery, idgen, mailer
from ..services import onboarding_settings as ons
from ..utils import audit, iso_utc, now_utc, public_base_url
from ..services import employee_import as imp

router = APIRouter(prefix="/api/onboarding", tags=["Onboarding delivery"])


def _settings_out(db: Session) -> dict:
    return {"settings": ons.get(db), "mail": mailer.status(),
            "next_ids": {a: idgen.preview(db, a) for a in ("employee", "student")}}


@router.get("/settings", summary="Delivery settings, e-mail status and the next IDs")
def get_settings_(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _settings_out(db)


class SettingsIn(BaseModel):
    id_formats: dict | None = None
    credential_method: Literal["activation", "temporary_password"] | None = None
    activation_hours: int | None = None
    auto_email: bool | None = None
    username_from_id: bool | None = None


@router.put("/settings", summary="Change ID formats and delivery settings")
def put_settings(body: SettingsIn, request: Request, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    try:
        changes = ons.validate(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ons.save(db, changes)
    audit(db, admin, "onboarding.settings_changed", "Changed onboarding delivery settings", entity_type="settings",
          details={k: v for k, v in changes.items()}, request=request)
    db.commit()
    return _settings_out(db)


@router.post("/mail-check", summary="Check the e-mail connection (Gmail authorisation); sends nothing")
def mail_check(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = mailer.check()
    if not out["ok"]:
        audit(db, admin, "onboarding.mail_check_failed", f"E-mail connection check failed: {out['message'][:160]}",
              entity_type="settings", request=request)
        db.commit()
    return {**out, "mail": mailer.status()}


class TestIn(BaseModel):
    to: str = Field(..., max_length=160)


@router.post("/test-email", summary="Send a test e-mail to an authorised address")
def test_email(body: TestIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    to = body.to.strip().lower()
    mail = mailer.Mail(to=to, subject="QR IntelliScan test e-mail",
                       text="This is a test e-mail from QR IntelliScan. E-mail delivery is working.\n",
                       html="<p>This is a test e-mail from <b>QR IntelliScan</b>. E-mail delivery is working.</p>")
    try:
        sent = mailer.send(mail, retries=2)
    except mailer.MailError as exc:
        audit(db, admin, "onboarding.test_email_failed", f"Test e-mail failed: {exc.message[:160]}",
              entity_type="settings", request=request)
        db.commit()
        raise HTTPException(502, {"reason": "mail_failed", "message": exc.message})
    audit(db, admin, "onboarding.test_email_sent", f"Test e-mail sent to {mailer.mask(to)} via {sent.provider}",
          entity_type="settings", request=request)
    db.commit()
    return {"ok": True, "provider": sent.provider}


# --------------------------------------------------------------------------- people of a form
def _person_rows(db: Session, subs: list[FormSubmission]) -> list[dict]:
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_([s.user_id for s in subs if s.user_id] or [-1])))}
    summary = delivery.summary_for(db, list(users))
    out = []
    for s in subs:
        u = users.get(s.user_id)
        p = delivery.person_for(db, u) if u else None
        act = activation.state(db, u) if u else {"status": "no_account", "expires_at": None}
        out.append({"submission_id": s.id, "reference": s.reference, "user_id": s.user_id,
                    "full_name": p.name if p else (s.values or {}).get("full_name"),
                    "code": p.code if p else None, "username": u.username if u else None,
                    "email": p.email if p else None, "phone": p.phone if p else None,
                    "approved_at": iso_utc(s.reviewed_at),
                    "activation": {"status": act["status"], "expires_at": iso_utc(act["expires_at"])},
                    "email_delivery": summary.get(s.user_id, {}).get("email") if u else None})
    return out


@router.get("/forms/{fid}/people", summary="Approved people of a form with activation and delivery status")
def people(fid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = db.get(CollectionForm, fid)
    if not f:
        raise HTTPException(404, "Form not found.")
    subs = list(db.scalars(select(FormSubmission).where(FormSubmission.form_id == fid,
                                                        FormSubmission.status == "approved")
                           .order_by(FormSubmission.reviewed_at.desc())))
    return _person_rows(db, subs)


class SendIn(BaseModel):
    submission_ids: list[int] = Field(..., min_length=1, max_length=500)
    resend: bool = False


def _sub_user(db: Session, sid: int) -> tuple[FormSubmission, User]:
    s = db.get(FormSubmission, sid)
    if not s or s.status != "approved" or not s.user_id:
        raise HTTPException(404, "This submission has no approved account.")
    u = db.get(User, s.user_id)
    if not u:
        raise HTTPException(404, "The account no longer exists.")
    return s, u


@router.post("/send", summary="Send (or resend) welcome e-mails with ID cards; one or many people")
def send(body: SendIn, request: Request, background: BackgroundTasks, admin: User = Depends(require_admin),
         db: Session = Depends(get_db)):
    results, queued = [], []
    kind = "resend" if body.resend else ("bulk" if len(body.submission_ids) > 1 else "manual")
    for sid in dict.fromkeys(body.submission_ids):
        try:
            s, u = _sub_user(db, sid)
            d = delivery.queue(db, u, kind=kind, requested_by=admin, submission_id=s.id, resend=body.resend)
            queued.append(d.id)
            results.append({"submission_id": sid, "status": "queued", "delivery_id": d.id})
        except HTTPException as exc:
            msg = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
            results.append({"submission_id": sid, "status": "skipped", "message": msg})
    if queued:
        audit(db, admin, "onboarding.emails_queued", f"Queued {len(queued)} welcome e-mail(s) ({kind})",
              entity_type="collection_form", details={"deliveries": queued}, request=request)
    db.commit()
    if queued:
        background.add_task(delivery.process_in_background, queued, public_base_url(request))
    return {"queued": len(queued), "results": results, "mail": mailer.status()}


@router.post("/deliveries/{did}/retry", summary="Retry a failed e-mail delivery")
def retry(did: int, request: Request, background: BackgroundTasks, admin: User = Depends(require_admin),
          db: Session = Depends(get_db)):
    d = db.get(CredentialDelivery, did)
    if not d:
        raise HTTPException(404, "Delivery not found.")
    new = delivery.retry(db, d, admin)
    audit(db, admin, "onboarding.email_retry", f"Retrying welcome e-mail (delivery #{d.id})", entity_type="user",
          entity_id=d.user_id, request=request)
    db.commit()
    background.add_task(delivery.process_in_background, [new.id], public_base_url(request))
    return delivery.delivery_out(new)


class OneIn(BaseModel):
    submission_id: int


@router.post("/activation-link", summary="Create a new activation link to copy (single use, expiring)")
def activation_link(body: OneIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    _, u = _sub_user(db, body.submission_id)
    out = delivery.copy_link(db, u, admin, public_base_url(None))
    db.commit()
    return {"link": out["link"], "expires_at": iso_utc(out["expires_at"])}


@router.get("/deliveries", summary="Delivery history")
def history(form_id: int | None = None, user_id: int | None = None, status: str | None = None, limit: int = 200,
            _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(CredentialDelivery).order_by(CredentialDelivery.id.desc()).limit(max(1, min(limit, 1000)))
    if user_id:
        stmt = stmt.where(CredentialDelivery.user_id == user_id)
    if status:
        stmt = stmt.where(CredentialDelivery.status == status)
    if form_id:
        stmt = stmt.join(FormSubmission, FormSubmission.id == CredentialDelivery.submission_id) \
            .where(FormSubmission.form_id == form_id)
    rows = list(db.scalars(stmt))
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({d.user_id for d in rows} or {-1})))}
    return [{**delivery.delivery_out(d), "full_name": users[d.user_id].full_name if d.user_id in users else None,
             "username": users[d.user_id].username if d.user_id in users else None} for d in rows]


# --------------------------------------------------------------------------- permanent account management
def _account(db: Session, uid: int) -> tuple[User, delivery.Person]:
    u = db.get(User, uid)
    p = delivery.person_for(db, u) if u else None
    if not u or p is None:
        raise HTTPException(404, "No employee or student account found.")
    return u, p


def _not_self(u: User, admin: User) -> None:
    if u.id == admin.id:
        raise HTTPException(400, "Use Account → Change password for your own account.")


@router.get("/accounts/{uid}", summary="Account details, activation status and e-mail delivery history")
def account(uid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    u, p = _account(db, uid)
    st = activation.state(db, u)
    rows = db.scalars(select(CredentialDelivery).where(CredentialDelivery.user_id == u.id,
                                                       CredentialDelivery.channel == "email")
                      .order_by(CredentialDelivery.id.desc()).limit(50))
    return {"user_id": u.id, "kind": p.kind, "full_name": p.name, "code": p.code, "username": u.username,
            "email": p.email, "is_active": u.is_active, "role": u.role,
            "login_url": f"{public_base_url(None).rstrip('/')}/login",
            "activation": {"status": st["status"], "expires_at": iso_utc(st["expires_at"])},
            "last_login_at": iso_utc(u.last_login_at), "password_changed_at": iso_utc(u.password_changed_at),
            "mail": mailer.status(), "deliveries": [delivery.delivery_out(d) for d in rows]}


class AccountSendIn(BaseModel):
    resend: bool = False


@router.post("/accounts/{uid}/send", summary="E-mail the ID card and account details (with a fresh activation link)")
def account_send(uid: int, body: AccountSendIn, request: Request, background: BackgroundTasks,
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u, p = _account(db, uid)
    d = delivery.queue(db, u, kind="resend" if body.resend else "manual", requested_by=admin, resend=body.resend)
    audit(db, admin, "onboarding.emails_queued", f"Queued the welcome e-mail for {p.code}", entity_type="user",
          entity_id=u.id, details={"deliveries": [d.id]}, request=request)
    db.commit()
    background.add_task(delivery.process_in_background, [d.id], public_base_url(request))
    return {**delivery.delivery_out(d), "mail": mailer.status()}


@router.post("/accounts/{uid}/activation-link", summary="Create a new activation link to copy (single use, expiring)")
def account_link(uid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u, _p = _account(db, uid)
    _not_self(u, admin)
    out = delivery.copy_link(db, u, admin, public_base_url(request))
    db.commit()
    return {"link": out["link"], "expires_at": iso_utc(out["expires_at"])}


@router.get("/accounts/{uid}/credential-slip.pdf", summary="Credential information slip (PDF, no password)")
def account_slip(uid: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u, p = _account(db, uid)
    pdf = delivery.slip_for(db, p, login_url=f"{public_base_url(request).rstrip('/')}/login")
    audit(db, admin, "account.slip_downloaded", f"Downloaded the credential slip of {p.code}", entity_type="user",
          entity_id=u.id, request=request)
    db.commit()
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{delivery.file_base(p)}_credentials.pdf"',
        "Cache-Control": "no-store"})


@router.get("/accounts/{uid}/id-card.pdf", summary="ID card as a print-ready PDF")
def account_card(uid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    _u, p = _account(db, uid)
    _png, pdf, base = delivery.card_files(db, p)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{base}.pdf"', "Cache-Control": "no-store"})


@router.post("/accounts/{uid}/temporary-password",
             summary="Generate a new temporary password (shown once, must be changed at next sign-in)")
def account_temp_password(uid: int, request: Request, admin: User = Depends(require_admin),
                          db: Session = Depends(get_db)):
    u, p = _account(db, uid)
    _not_self(u, admin)
    if not u.is_active:
        raise HTTPException(409, "This account is deactivated. Reactivate it first.")
    pw = imp.temp_password(u.username, u.email)
    u.password_hash = imp.hash_password(pw)
    u.must_change_password = True
    u.temp_password_expires_at = now_utc() + timedelta(days=imp.TEMP_PASSWORD_DAYS)
    u.password_changed_at = now_utc()                     # signs out existing sessions
    activation.revoke_except(db, u.id)                    # older activation links stop working
    audit(db, admin, "account.temp_password_issued", f"Issued a temporary password for {u.username}",
          entity_type="user", entity_id=u.id, request=request)
    db.commit()
    slip = delivery.slip_for(db, p, login_url=f"{public_base_url(request).rstrip('/')}/login", temp_password=pw,
                             temp_expires=u.temp_password_expires_at)
    return {"username": u.username, "code": p.code, "full_name": p.name, "temp_password": pw,
            "expires_at": iso_utc(u.temp_password_expires_at), "slip_filename": f"{delivery.file_base(p)}_credentials.pdf",
            "slip_pdf": base64.b64encode(slip).decode()}
