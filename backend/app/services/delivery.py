"""Delivery of sign-in details and the QR ID card by e-mail (automatically after approval, or on demand).
One welcome e-mail carries the account details, a single-use activation link and two PDF attachments: the QR ID
card and the credential information slip. E-mail only - no WhatsApp or SMS.

Rules
- An approval never depends on delivery: deliveries are queued after the approval is committed and sent in the
  background. A failure is recorded (status failed, sanitised reason) and can be retried separately.
- At most one e-mail per person is queued or being sent at a time (unique open_key); the move from pending to
  sending is a compare-and-swap UPDATE, so a double click or two administrators cannot send it twice.
- Sending again after a successful e-mail needs an explicit Resend.
- Each e-mail carries a new single-use activation link while the account is not yet activated. Older links are
  revoked only after the new e-mail has gone out, so a failed resend never breaks a link the person already has.
- Links, tokens and secrets are never written to logs, audit entries or delivery records.
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import CredentialDelivery, Employee, FormSubmission, StudentProfile, User
from ..utils import audit, now_utc, public_base_url, qr_url, to_local
from . import activation, credential_slip, mailer
from .company import get_company
from .id_cards import card_image, card_logo, card_pdf, card_png, card_site

log = logging.getLogger("qr_intelliscan.delivery")
OPEN = ("pending", "sending")


# --------------------------------------------------------------------------- who
@dataclass
class Person:
    user: User
    kind: str                       # employee | student
    code: str
    name: str
    email: str | None
    phone: str | None
    title: str                      # designation / programme
    unit: str                       # department / batch · institution
    record: object                  # Employee or StudentProfile


def person_for(db: Session, user: User) -> Person | None:
    e = db.scalar(select(Employee).where(Employee.user_id == user.id))
    if e is not None:
        return Person(user, "employee", e.employee_code, e.full_name, e.work_email or user.email, e.work_phone,
                      e.designation or "", e.department or "", e)
    p = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user.id))
    if p is not None:
        unit = " · ".join(x for x in (p.batch, p.institution) if x) or "Student"
        return Person(user, "student", p.student_code, p.full_name, user.email, p.phone, p.program or "", unit, p)
    return None


def _card(db: Session, person: Person):
    from types import SimpleNamespace
    c = get_company(db)
    r = person.record
    obj = r if person.kind == "employee" else SimpleNamespace(
        employee_code=r.student_code, full_name=r.full_name, designation=r.program, department=person.unit,
        photo_path=r.photo_path, qr_token=r.qr_token, joined_on=None)
    url = qr_url("e" if person.kind == "employee" else "s", r.qr_token)
    badge, label = ("EMPLOYEE", "Employee ID") if person.kind == "employee" else ("STUDENT", "Student ID")
    img = card_image(obj, c.name, url, card_site(c.website), badge=badge, id_label=label, logo=card_logo(c))
    return c, img


def card_files(db: Session, person: Person) -> tuple[bytes, bytes, str]:
    _, img = _card(db, person)
    safe = re.sub(r"[^A-Za-z0-9]+", "-", person.name).strip("-")[:40] or "id-card"
    return card_png(img), card_pdf(img), f"{person.code}_{safe}_ID-card"


def _date(d) -> str | None:
    return d.strftime("%d/%m/%Y") if d else None


def slip_for(db: Session, person: Person, *, login_url: str, link_expires: datetime | None = None,
             temp_password: str | None = None, temp_expires: datetime | None = None) -> bytes:
    """Credential information slip PDF. Contains a password only when one was generated in this request."""
    user = person.user
    if temp_password:
        state = "temporary_password"
    elif link_expires is not None:
        state = "link_sent"
    else:
        st = activation.state(db, user)
        state = st["status"]
        link_expires = st["expires_at"] if state == "link_sent" else None
        temp_expires = st["expires_at"] if state == "temporary_password" else None
    return credential_slip.slip_pdf(
        company=get_company(db), kind=person.kind, name=person.name, code=person.code, username=user.username,
        email=person.email, title=person.title, unit=person.unit,
        joined=_date(getattr(person.record, "joined_on", None)), login_url=login_url, state=state,
        link_expires=_fmt(link_expires) if link_expires else None, temp_password=temp_password,
        temp_expires=_fmt(temp_expires) if temp_expires else None, generated_at=to_local(now_utc()))


def file_base(person: Person) -> str:
    return f"{person.code}_{re.sub(r'[^A-Za-z0-9]+', '-', person.name).strip('-')[:40] or 'account'}"


# --------------------------------------------------------------------------- e-mail content
def _fmt(dt: datetime | None) -> str:
    return to_local(dt).strftime("%d/%m/%Y, %I:%M %p IST") if dt else ""


def compose(db: Session, person: Person, *, login_url: str, link: str | None, expires_at: datetime | None) -> mailer.Mail:
    c, img = _card(db, person)
    company = c.name or "AI SAMRAT"
    id_label = "Employee ID" if person.kind == "employee" else "Student ID"
    username = person.user.username
    subject = f"Welcome to {company} - your QR IntelliScan account and ID card"
    rows = [("Name", person.name), (id_label, person.code), ("Username", f"{username} (not case-sensitive)"),
            ("Designation" if person.kind == "employee" else "Course / Program", person.title),
            ("Department" if person.kind == "employee" else "Batch", person.unit)]
    joined = getattr(person.record, "joined_on", None)
    if joined:
        rows.append(("Date of Joining", joined.strftime("%d/%m/%Y")))
    text_rows = "\n".join(f"  {k}: {v}" for k, v in rows if v)
    if link:
        act_text = (f"Activate your account and choose your password (single use, valid until {_fmt(expires_at)}):\n"
                    f"  {link}\n")
    else:
        act_text = "Your account is already active. Sign in with your username and password.\n"
    text = (f"Dear {person.name},\n\nWelcome to {company}! Your QR IntelliScan account has been created.\n\n"
            f"{text_rows}\n\n{act_text}\nSign in: {login_url}\n\n"
            f"Attached (PDF): your QR identity card and your credential information slip. Scanning the card's QR "
            f"code shows your verified profile.\n\nFor your security: this link works only once and we will never ask for your "
            f"password. If you did not expect this e-mail, please ignore it and inform your administrator.\n\n"
            f"Regards,\n{company}\n")
    e = html.escape
    table = "".join(f'<tr><td style="padding:6px 12px 6px 0;color:#5B6B8C;white-space:nowrap">{e(k)}</td>'
                    f'<td style="padding:6px 0;color:#0B1530;font-weight:600">{e(v)}</td></tr>' for k, v in rows if v)
    logo = card_logo(c)
    inline = []
    if logo is not None:
        import io
        buf = io.BytesIO()
        lg = logo.copy()
        lg.thumbnail((360, 96))
        lg.save(buf, format="PNG")
        inline.append(("company-logo", mailer.Attachment("logo.png", "image/png", buf.getvalue())))
        head = '<img src="cid:company-logo" alt="' + e(company) + '" style="max-height:44px;display:block">'
    else:
        head = f'<div style="font-size:20px;font-weight:700;color:#fff">{e(company)}</div>'
    if link:
        button = (f'<p style="margin:24px 0 8px"><a href="{e(link)}" style="background:#4F46E5;color:#fff;'
                  f'text-decoration:none;padding:12px 22px;border-radius:10px;font-weight:600;display:inline-block">'
                  f'Activate your account</a></p><p style="margin:0;color:#5B6B8C;font-size:13px">Single use · valid '
                  f'until {e(_fmt(expires_at))}. You will choose your own password.</p>')
    else:
        button = ('<p style="margin:24px 0 8px;color:#0B1530">Your account is already active - sign in with your '
                  'username and password.</p>')
    body = f"""<!DOCTYPE html><html><body style="margin:0;background:#F4F6FB;font-family:Inter,Segoe UI,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F4F6FB;padding:24px 0"><tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #DCE3F0">
<tr><td style="background:#0B1530;padding:22px 28px">{head}</td></tr>
<tr><td style="padding:28px">
<h1 style="margin:0 0 8px;font-size:22px;color:#0B1530">Welcome to {e(company)}, {e(person.name.split()[0])}!</h1>
<p style="margin:0 0 18px;color:#334155;line-height:1.5">Your QR IntelliScan account and QR identity card are ready.</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="font-size:14px">{table}</table>
{button}
<p style="margin:22px 0 0;font-size:14px;color:#334155">Sign in at <a href="{e(login_url)}" style="color:#4F46E5">{e(login_url)}</a></p>
<p style="margin:18px 0 0;font-size:14px;color:#334155;line-height:1.5">Attached as PDF files: your <b>QR identity card</b> and your <b>credential information slip</b>. Scanning the card's QR code opens your verified profile.</p>
<p style="margin:22px 0 0;padding:12px 14px;background:#EEF2FF;border-radius:10px;font-size:12px;color:#4338CA;line-height:1.5">For your security, the activation link works only once. {e(company)} will never ask for your password. If you did not expect this e-mail, ignore it and tell your administrator.</p>
</td></tr>
<tr><td style="padding:16px 28px;background:#F8FAFC;color:#8A97B4;font-size:12px">{e(company)}{(' · ' + e(card_site(c.website))) if card_site(c.website) else ''} · Sent by QR IntelliScan</td></tr>
</table></td></tr></table></body></html>"""
    safe = re.sub(r"[^A-Za-z0-9]+", "-", person.name).strip("-")[:40] or "id-card"
    slip = slip_for(db, person, login_url=login_url, link_expires=expires_at if link else None)
    return mailer.Mail(to=person.email or "", subject=subject, text=text, html=body,
                       attachments=[mailer.Attachment(f"{person.code}_{safe}_ID-card.pdf", "application/pdf",
                                                      card_pdf(img)),
                                    mailer.Attachment(f"{person.code}_{safe}_credentials.pdf", "application/pdf",
                                                      slip)],
                       inline=inline)


# --------------------------------------------------------------------------- queue / send
def _key(user_id: int, channel: str = "email") -> str:
    return f"{channel}:{user_id}"


def last_sent(db: Session, user_id: int) -> CredentialDelivery | None:
    return db.scalar(select(CredentialDelivery).where(CredentialDelivery.user_id == user_id,
                                                      CredentialDelivery.channel == "email",
                                                      CredentialDelivery.status == "sent")
                     .order_by(CredentialDelivery.id.desc()))


def queue(db: Session, user: User, *, kind: str, requested_by: User | None, submission_id: int | None = None,
          resend: bool = False) -> CredentialDelivery:
    """Create a pending e-mail delivery. Raises HTTPException 409 for duplicates, 422 without an address."""
    person = person_for(db, user)
    if person is None:
        raise HTTPException(422, "This account has no employee or student identity to send.")
    if not person.email:
        raise HTTPException(422, "No e-mail address is recorded for this person.")
    if not user.is_active:
        raise HTTPException(409, "This account is deactivated.")
    prev = last_sent(db, user.id)
    if prev is not None and not resend:
        raise HTTPException(409, {"reason": "already_sent", "message": f"Already sent on {_fmt(prev.sent_at)}. "
                                  "Use Resend to send it again."})
    d = CredentialDelivery(user_id=user.id, submission_id=submission_id, channel="email", kind=kind,
                           status="pending", recipient=person.email, open_key=_key(user.id),
                           requested_by=requested_by.id if requested_by else None)
    try:
        with db.begin_nested():
            db.add(d)
            db.flush()
    except IntegrityError:
        raise HTTPException(409, {"reason": "in_progress", "message": "An e-mail to this person is already being "
                                  "sent. Wait for it to finish."})
    return d


def process(db: Session, delivery_id: int, base_url: str | None = None) -> CredentialDelivery:
    """Send one pending delivery. Never raises for delivery problems: the outcome is stored on the row."""
    claimed = db.execute(update(CredentialDelivery).where(CredentialDelivery.id == delivery_id,
                                                          CredentialDelivery.status == "pending")
                         .values(status="sending", updated_at=now_utc(),
                                 attempts=CredentialDelivery.attempts + 1)
                         .execution_options(synchronize_session=False))
    db.commit()
    d = db.get(CredentialDelivery, delivery_id)
    db.refresh(d)
    if claimed.rowcount != 1:
        return d                                             # someone else is sending it (or it is finished)
    base = (base_url or public_base_url(None)).rstrip("/")
    user = db.get(User, d.user_id)
    person = person_for(db, user) if user else None
    act_row = None
    try:
        if person is None or not person.email:
            raise mailer.MailError("No identity or e-mail address for this account.")
        d.recipient = person.email
        link = expires = None
        if activation.is_pending(user) or user.must_change_password:
            act_row, token = activation.issue(db, user, d.requester, revoke_others=False)
            link, expires = activation.link(base, token), act_row.expires_at
            d.activation_id = act_row.id
        mail = compose(db, person, login_url=f"{base}/login", link=link, expires_at=expires)
        sent = mailer.send(mail)
    except mailer.MailError as exc:
        if act_row is not None:
            act_row.revoked_at = now_utc()                   # never delivered: the link must not work
        d.status, d.last_error, d.open_key = "failed", exc.message[:300], None
        d.provider = mailer.provider()
        audit(db, None, "onboarding.email_failed", f"Welcome e-mail to {person.code if person else user.id} "
              f"failed: {exc.message[:160]}", entity_type="user", entity_id=d.user_id,
              details={"delivery_id": d.id, "attempts": d.attempts})
        db.commit()
        return d
    except Exception:                                        # unexpected bug: record it, keep the approval
        log.exception("delivery %s crashed", d.id)
        if act_row is not None:
            act_row.revoked_at = now_utc()
        d.status, d.last_error, d.open_key = "failed", "Internal error while preparing the e-mail.", None
        db.commit()
        return d
    if act_row is not None:
        activation.revoke_except(db, user.id, act_row.id)    # the newest delivered link is the valid one
    d.status, d.sent_at, d.open_key, d.last_error = "sent", now_utc(), None, None
    d.provider, d.provider_ref = sent.provider, sent.ref
    audit(db, None, "onboarding.email_sent", f"Welcome e-mail with ID card sent to {person.code}",
          entity_type="user", entity_id=d.user_id,
          details={"delivery_id": d.id, "provider": sent.provider, "to": mailer.mask(person.email)})
    db.commit()
    return d


def process_in_background(ids: list[int], base_url: str) -> None:
    """Runs after the response (FastAPI BackgroundTasks) with its own database session."""
    from ..database import SessionLocal
    for i in ids:
        with SessionLocal() as db:
            try:
                process(db, i, base_url)
            except Exception:
                log.exception("background delivery %s failed", i)


def retry(db: Session, d: CredentialDelivery, admin: User) -> CredentialDelivery:
    if d.status != "failed":
        raise HTTPException(409, f"Only failed deliveries can be retried (this one is {d.status}).")
    if d.channel != "email":
        raise HTTPException(409, "Only e-mail deliveries can be retried.")
    user = db.get(User, d.user_id)
    return queue(db, user, kind="retry", requested_by=admin, submission_id=d.submission_id, resend=True)


def recover_interrupted(db: Session, older_than_s: int = 600) -> int:
    """Deliveries left pending/sending by a restart become failed (retry is explicit; nothing is resent blindly)."""
    from datetime import timedelta
    cutoff = now_utc() - timedelta(seconds=older_than_s)
    res = db.execute(update(CredentialDelivery).where(CredentialDelivery.status.in_(OPEN),
                                                      CredentialDelivery.updated_at < cutoff)
                     .values(status="failed", open_key=None,
                             last_error="Interrupted (the server restarted before sending). Use Retry.")
                     .execution_options(synchronize_session=False))
    db.commit()
    return res.rowcount or 0


# --------------------------------------------------------------------------- activation links
def copy_link(db: Session, user: User, admin: User, base_url: str) -> dict:
    if not (activation.is_pending(user) or user.must_change_password):
        raise HTTPException(409, "This account is already activated.")
    act, token = activation.issue(db, user, admin, revoke_others=False)
    audit(db, admin, "onboarding.link_copied", f"Created an activation link for {user.username}",
          entity_type="user", entity_id=user.id)
    return {"link": activation.link(base_url, token), "expires_at": act.expires_at}


# --------------------------------------------------------------------------- read models
def delivery_out(d: CredentialDelivery) -> dict:
    from ..utils import iso_utc
    return {"id": d.id, "user_id": d.user_id, "submission_id": d.submission_id, "channel": d.channel,
            "kind": d.kind, "status": d.status, "recipient": d.recipient, "attempts": d.attempts,
            "error": d.last_error, "provider": d.provider, "created_at": iso_utc(d.created_at),
            "sent_at": iso_utc(d.sent_at), "requested_by": d.requester.full_name if d.requester else "Automatic"}


def summary_for(db: Session, user_ids: list[int]) -> dict[int, dict]:
    """Latest e-mail delivery per user (one query)."""
    out: dict[int, dict] = {u: {"email": None} for u in user_ids}
    if not user_ids:
        return out
    for d in db.scalars(select(CredentialDelivery).where(CredentialDelivery.user_id.in_(user_ids))
                        .where(CredentialDelivery.channel == "email").order_by(CredentialDelivery.id)):
        out[d.user_id]["email"] = delivery_out(d)
    return out
