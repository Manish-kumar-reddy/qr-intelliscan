"""Outgoing e-mail with no paid service.

Providers (MAIL_PROVIDER):
- gmail_api: the Gmail API over HTTPS with an OAuth refresh token for the sending Gmail / Google Workspace account
  (scope gmail.send only). HTTPS (port 443) works on Render's free plan, which blocks the SMTP ports.
- smtp:      any SMTP server, e.g. smtp.gmail.com with an App Password. For local installs (blocked on Render free).
- outbox:    writes each message as an .eml file to MAIL_OUTBOX_DIR - for testing; nothing leaves the machine.
- none:      e-mail is off; callers record the delivery as failed with a clear reason.

Secrets (client secret, refresh token, SMTP password, access tokens) are never logged or returned, and error
messages are reduced to short, sanitised descriptions. MAIL_ALLOWED_RECIPIENTS restricts sending to approved test
addresses while the feature is being tried out.
"""
from __future__ import annotations

import base64
import logging
import re
import smtplib
import ssl
import threading
import time
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

import httpx

from ..config import BACKEND_DIR, get_settings

log = logging.getLogger("qr_intelliscan.mail")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
RETRIES = 3                 # attempts per send for temporary failures (network, 429, 5xx)


class MailError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.message, self.retryable = message, retryable


@dataclass
class Attachment:
    filename: str
    mime: str
    data: bytes


@dataclass
class Mail:
    to: str
    subject: str
    text: str
    html: str | None = None
    attachments: list[Attachment] = field(default_factory=list)
    inline: list[tuple[str, Attachment]] = field(default_factory=list)       # (content-id, image)


@dataclass
class Sent:
    provider: str
    ref: str | None


# --------------------------------------------------------------------------- configuration
def provider() -> str:
    return (get_settings().mail_provider or "none").strip().lower()


def sender() -> str:
    return (get_settings().mail_from or "").strip()


def status() -> dict:
    """Configuration summary for administrators. Never includes secrets."""
    s, p = get_settings(), provider()
    problem = None
    if p == "gmail_api":
        missing = [n for n, v in (("GMAIL_CLIENT_ID", s.gmail_client_id), ("GMAIL_CLIENT_SECRET", s.gmail_client_secret),
                                  ("GMAIL_REFRESH_TOKEN", s.gmail_refresh_token), ("MAIL_FROM", s.mail_from)) if not v]
        problem = f"Missing settings: {', '.join(missing)}." if missing else None
    elif p == "smtp":
        missing = [n for n, v in (("SMTP_HOST", s.smtp_host), ("MAIL_FROM", s.mail_from)) if not v]
        problem = f"Missing settings: {', '.join(missing)}." if missing else None
    elif p == "outbox":
        problem = None
    elif p == "none":
        problem = "E-mail delivery is not configured (MAIL_PROVIDER=none)."
    else:
        problem = f"Unknown MAIL_PROVIDER '{p}'."
    allowed = allowlist()
    auth = dict(_auth) if p == "gmail_api" else {"error": None, "error_at": None, "ok_at": None}
    return {"provider": p, "configured": problem is None, "problem": problem, "sender": sender() or None,
            "healthy": problem is None and not auth["error"], "auth_error": auth["error"],
            "auth_error_at": auth["error_at"], "auth_ok_at": auth["ok_at"],
            "test_mode": bool(allowed), "allowed_recipients": sorted(allowed),
            "label": {"gmail_api": "Gmail API", "smtp": "SMTP", "outbox": "Local outbox (testing - not sent)",
                      "none": "Not configured"}.get(p, p)}


def allowlist() -> set[str]:
    return {x.strip().lower() for x in (get_settings().mail_allowed_recipients or "").split(",") if x.strip()}


def recipient_allowed(addr: str) -> bool:
    allowed = allowlist()
    if not allowed:
        return True
    a = addr.lower()
    return a in allowed or any(x.startswith("@") and a.endswith(x) for x in allowed)


def mask(addr: str | None) -> str:
    """a***@example.com - for logs."""
    if not addr or "@" not in addr:
        return "?"
    name, dom = addr.split("@", 1)
    return f"{name[:1]}***@{dom}"


# --------------------------------------------------------------------------- MIME
def build(mail: Mail) -> EmailMessage:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = formataddr((s.mail_from_name or "QR IntelliScan", sender() or "no-reply@localhost"))
    msg["To"] = mail.to
    msg["Subject"] = mail.subject
    msg["Message-ID"] = make_msgid(domain=(sender().split("@")[-1] if "@" in sender() else "qr-intelliscan.local"))
    if s.mail_reply_to:
        msg["Reply-To"] = s.mail_reply_to
    msg.set_content(mail.text)
    if mail.html:
        msg.add_alternative(mail.html, subtype="html")
        if mail.inline:
            html_part = msg.get_payload()[-1]
            for cid, img in mail.inline:
                maintype, subtype = img.mime.split("/", 1)
                html_part.add_related(img.data, maintype=maintype, subtype=subtype, cid=f"<{cid}>",
                                      filename=img.filename, disposition="inline")
    for a in mail.attachments:
        maintype, subtype = a.mime.split("/", 1)
        msg.add_attachment(a.data, maintype=maintype, subtype=subtype, filename=a.filename)
    return msg


# --------------------------------------------------------------------------- Gmail API
_token_lock = threading.Lock()
_token: dict = {"value": None, "expires": 0.0}
# Last known Gmail authorisation state of this process, shown to administrators (never contains secrets).
_auth: dict = {"error": None, "error_at": None, "ok_at": None}


def _auth_failed(message: str) -> None:
    from ..utils import iso_utc, now_utc
    _auth.update(error=message, error_at=iso_utc(now_utc()))
    log.warning("Gmail authorisation problem: %s", message)


def _auth_ok() -> None:
    from ..utils import iso_utc, now_utc
    _auth.update(error=None, error_at=None, ok_at=iso_utc(now_utc()))


def _google_error(r: httpx.Response) -> str:
    try:
        j = r.json()
    except ValueError:
        return f"HTTP {r.status_code}"
    err = j.get("error")
    if isinstance(err, dict):
        return f"HTTP {r.status_code}: {str(err.get('message') or err.get('status') or '')[:160]}"
    return f"HTTP {r.status_code}: {str(j.get('error_description') or err or '')[:160]}"


def _access_token(client: httpx.Client, force: bool = False) -> str:
    s = get_settings()
    with _token_lock:
        if not force and _token["value"] and time.time() < _token["expires"] - 60:
            return _token["value"]
        try:
            r = client.post(TOKEN_URL, data={"client_id": s.gmail_client_id, "client_secret": s.gmail_client_secret,
                                             "refresh_token": s.gmail_refresh_token, "grant_type": "refresh_token"})
        except httpx.HTTPError as exc:
            raise MailError(f"Could not reach Google's sign-in service ({type(exc).__name__}).", retryable=True)
        if r.status_code != 200:
            body = {}
            try:
                body = r.json()
            except ValueError:
                pass
            if body.get("error") in ("invalid_grant", "unauthorized_client", "invalid_client"):
                msg = ("Gmail authorisation is no longer valid (expired or revoked). Run the Gmail authorisation "
                       "step again and update GMAIL_REFRESH_TOKEN (docs/EMAIL_SETUP.md). If this happens every 7 "
                       "days, publish the Google OAuth app to 'In production'.")
                _auth_failed(msg)
                raise MailError(msg)
            msg = f"Google sign-in failed ({_google_error(r)})."
            if r.status_code < 500:
                _auth_failed(msg)
            raise MailError(msg, retryable=r.status_code >= 500)
        j = r.json()
        _auth_ok()
        _token["value"], _token["expires"] = j["access_token"], time.time() + int(j.get("expires_in", 3600))
        return _token["value"]


def _send_gmail(msg: EmailMessage) -> Sent:
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    with httpx.Client(timeout=get_settings().mail_timeout) as c:
        for refresh in (False, True):
            tok = _access_token(c, force=refresh)
            try:
                r = c.post(SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {tok}"})
            except httpx.HTTPError as exc:
                raise MailError(f"Could not reach Gmail ({type(exc).__name__}).", retryable=True)
            if r.status_code == 401 and not refresh:
                continue                                   # access token expired early: refresh once
            if r.status_code == 200:
                return Sent("gmail_api", str(r.json().get("id") or "")[:120] or None)
            retry = r.status_code == 429 or r.status_code >= 500
            if r.status_code == 403 and "quota" in r.text.lower():
                raise MailError("Gmail's daily sending limit was reached. Try again tomorrow.", retryable=False)
            raise MailError(f"Gmail refused the message ({_google_error(r)}).", retryable=retry)
    raise MailError("Gmail rejected the authorisation.")


def check() -> dict:
    """Connection check for administrators: no message is sent. Never raises."""
    st = status()
    if not st["configured"]:
        return {"ok": False, "message": st["problem"]}
    if provider() != "gmail_api":
        return {"ok": True, "message": f"{st['label']} is configured (no live check for this provider)."}
    try:
        gmail_check()
        return {"ok": True, "message": f"Gmail authorisation is valid; e-mails are sent from {sender()}."}
    except MailError as exc:
        return {"ok": False, "message": exc.message}


def gmail_check() -> dict:
    """Confirm the authorisation works and which mailbox it sends from (no message is sent)."""
    with httpx.Client(timeout=get_settings().mail_timeout) as c:
        tok = _access_token(c, force=True)
        r = c.get(PROFILE_URL, headers={"Authorization": f"Bearer {tok}"})
    if r.status_code == 403:
        # gmail.send alone cannot read the profile; the token itself was accepted.
        return {"ok": True, "mailbox": None}
    if r.status_code != 200:
        raise MailError(f"Gmail check failed ({_google_error(r)}).")
    return {"ok": True, "mailbox": r.json().get("emailAddress")}


# --------------------------------------------------------------------------- SMTP / outbox
def _send_smtp(msg: EmailMessage) -> Sent:
    s = get_settings()
    try:
        ctx = ssl.create_default_context()
        if s.smtp_port == 465:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.mail_timeout, context=ctx)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.mail_timeout)
        with server:
            if s.smtp_port != 465 and s.smtp_starttls:
                server.starttls(context=ctx)
            if s.smtp_username:
                server.login(s.smtp_username, s.smtp_password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise MailError("The SMTP server rejected the username or password.")
    except smtplib.SMTPRecipientsRefused:
        raise MailError("The SMTP server refused the recipient address.")
    except (smtplib.SMTPException, OSError) as exc:
        raise MailError(f"SMTP delivery failed ({type(exc).__name__}).", retryable=True)
    return Sent("smtp", str(msg["Message-ID"])[:120])


def outbox_dir() -> Path:
    p = Path(get_settings().mail_outbox_dir)
    return p if p.is_absolute() else BACKEND_DIR / p


def _send_outbox(msg: EmailMessage) -> Sent:
    d = outbox_dir()
    d.mkdir(parents=True, exist_ok=True)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{abs(hash(msg['Message-ID'])) % 10**8:08d}.eml"
    path = d / name
    path.write_bytes(msg.as_bytes())
    path.chmod(0o600)
    return Sent("outbox", name)


# --------------------------------------------------------------------------- send
def send(mail: Mail, *, retries: int = RETRIES, sleep=time.sleep) -> Sent:
    """Send with bounded retries for temporary failures. Raises MailError with a sanitised message."""
    if not EMAIL_RE.match(mail.to or ""):
        raise MailError("The recipient's e-mail address is missing or invalid.")
    if not recipient_allowed(mail.to):
        raise MailError("Test mode: this address is not in MAIL_ALLOWED_RECIPIENTS, so nothing was sent.")
    st = status()
    if not st["configured"]:
        raise MailError(st["problem"])
    msg = build(mail)
    fn = {"gmail_api": _send_gmail, "smtp": _send_smtp, "outbox": _send_outbox}[provider()]
    delay = 1.5
    for attempt in range(1, retries + 1):
        try:
            out = fn(msg)
            log.info("mail sent via %s to %s", out.provider, mask(mail.to))
            return out
        except MailError as exc:
            log.warning("mail to %s failed (attempt %d/%d): %s", mask(mail.to), attempt, retries, exc.message)
            if not exc.retryable or attempt == retries:
                raise
            sleep(delay)
            delay *= 2
    raise MailError("E-mail could not be sent.")
