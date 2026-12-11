"""Automatic onboarding: sequential IDs, activation links, welcome e-mails with ID card and credential slip PDFs,
permanent account management, Date of Joining and Blood Group. E-mail goes to a temporary outbox (MAIL_PROVIDER=outbox) - nothing is sent."""
import base64
import email
import re
import threading
from datetime import timedelta
from email import policy

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import AccountActivation, ActivityLog, CredentialDelivery, Employee, User
from app.services import delivery, idgen, mailer
from app.services.employee_import import parse_blood_group

from .conftest import login
from .test_collect import emp_values, make_form, stu_values, submit, subs, tag


def outbox_messages():
    d = mailer.outbox_dir()
    files = sorted(d.glob("*.eml"), key=lambda p: p.stat().st_mtime) if d.exists() else []
    return [email.message_from_bytes(p.read_bytes(), policy=policy.default) for p in files]


def last_mail_to(addr):
    for m in reversed(outbox_messages()):
        if m["To"] == addr:
            return m
    raise AssertionError(f"no e-mail to {addr}")


def body_text(m):
    return m.get_body(preferencelist=("plain",)).get_content()


def approve(client, admin, form, ids):
    r = client.post(f"/api/collect/forms/{form['id']}/approve", json={"ids": ids}, headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def new_employee(client, admin, form=None, **over):
    f = form or make_form(client, admin)
    t = tag()
    vals = emp_values(t, **over)
    assert submit(client, f, vals).status_code == 201, vals
    s = next(x for x in subs(client, admin, f) if x["values"]["email"] == vals["email"])
    return f, s, vals


def token_from(m):
    return re.search(r"/activate#([A-Za-z0-9_-]{20,})", body_text(m)).group(1)


# --------------------------------------------------------------------------- IDs
def test_sequential_ids_username_and_existing_codes_skipped(client, admin):
    f = make_form(client, admin)
    with SessionLocal() as db:
        idgen.allocate(db, "employee")             # make sure the counter exists (this number stays unused)
        db.commit()
        nxt = idgen.preview(db, "employee")
        n = int(nxt[len("AISEMP"):])
        # A code typed by hand earlier must never be issued again.
        db.add(Employee(employee_code=f"AISEMP{n + 1}", full_name="Hand Made", designation="X", department="Y"))
        db.commit()
    ids = []
    for _ in range(3):
        _, s, _ = new_employee(client, admin, f)
        ids.append(s["id"])
    res = approve(client, admin, f, ids)["results"]
    codes = [r["code"] for r in res]
    nums = [int(c[len("AISEMP"):]) for c in codes]
    assert codes[0] == f"AISEMP{n}" and nums == [n, n + 2, n + 3]          # n+1 was taken: skipped
    assert all(r["username"] == r["code"].lower() for r in res)
    # The ID works as the username in any case once activated (login ignores case).
    with SessionLocal() as db:
        m = last_mail_to(db.get(User, res[0]["user_id"]).email)
    assert client.post("/api/auth/activate", json={"token": token_from(m), "password": "Strong#Pass2026"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": codes[0], "password": "Strong#Pass2026"}).status_code == 200


def test_id_format_settings_and_validation(client, admin):
    r = client.put("/api/onboarding/settings", json={"id_formats": {"employee": {"prefix": "bad prefix!"}}},
                   headers=admin)
    assert r.status_code == 422
    r = client.put("/api/onboarding/settings", json={"id_formats": {"employee": {"prefix": "QAEMP", "start": 5000,
                                                                                  "digits": 5}}}, headers=admin)
    assert r.status_code == 200 and r.json()["next_ids"]["employee"] == "QAEMP05000"
    try:
        f, s, _ = new_employee(client, admin)
        assert approve(client, admin, f, [s["id"]])["results"][0]["code"] == "QAEMP05000"
    finally:
        client.put("/api/onboarding/settings", json={"id_formats": {"employee": {"prefix": "AISEMP", "start": 1001,
                                                                                 "digits": 4}}}, headers=admin)


def test_concurrent_allocation_never_duplicates():
    out, errors = [], []

    def worker():
        try:
            with SessionLocal() as db:
                for _ in range(5):
                    out.append(idgen.allocate(db, "intern", check_username=False))
                    db.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(out) == 20 and len(set(out)) == 20


# --------------------------------------------------------------------------- e-mail + activation
def test_approval_sends_welcome_email_with_card_and_activation(client, admin):
    f, s, vals = new_employee(client, admin, joining_date="05/01/2026", blood_group="b positive")
    out = approve(client, admin, f, [s["id"]])
    r = out["results"][0]
    assert out["delivery"]["queued"] == 1 and "temp_password" not in r
    m = last_mail_to(vals["email"])
    text = body_text(m)
    assert vals["full_name"] in text and r["code"] in text and r["username"] in text
    assert "https://intelliscan.test/login" in text and "Date of Joining: 05/01/2026" in text
    assert "B+" not in text                                       # blood group is never e-mailed
    atts = {p.get_filename(): p.get_content() for p in m.iter_attachments()}
    assert sorted(n.split("_")[-1] for n in atts) == ["ID-card.pdf", "credentials.pdf"]   # both as PDF, one e-mail
    assert all(n.startswith(r["code"]) and b[:4] == b"%PDF" for n, b in atts.items())
    token = token_from(m)
    with SessionLocal() as db:
        d = db.scalar(select(CredentialDelivery).where(CredentialDelivery.user_id == r["user_id"]))
        assert d.status == "sent" and d.provider == "outbox" and d.open_key is None
        e = db.scalar(select(Employee).where(Employee.employee_code == r["code"]))
        assert e.joined_on.isoformat() == "2026-01-05" and e.blood_group == "B+"
        # The token is stored only as a hash, and never in audit entries or delivery records.
        assert not db.scalar(select(AccountActivation).where(AccountActivation.token_hash == token))
        logs = " ".join(f"{a.summary} {a.details}" for a in db.scalars(select(ActivityLog)))
        assert token not in logs and "B+" not in logs
    # Activation page data, weak password refused, activation, login, single use.
    chk = client.post("/api/auth/activation/check", json={"token": token})
    assert chk.status_code == 200 and chk.json()["username"] == r["username"]
    assert client.post("/api/auth/activate", json={"token": token, "password": "password"}).status_code == 422
    ok = client.post("/api/auth/activate", json={"token": token, "password": "Welcome#2026x"})
    assert ok.status_code == 200
    h = login(client, r["username"], "Welcome#2026x")
    assert client.get("/api/auth/me", headers=h).json()["must_change_password"] is False
    assert client.post("/api/auth/activate", json={"token": token, "password": "Other#2026xx"}).status_code == 410
    assert client.post("/api/auth/activation/check", json={"token": "x" * 43}).status_code == 404


def test_expired_link_and_resend_replaces_old_link(client, admin, freeze):
    f, s, vals = new_employee(client, admin)
    r = approve(client, admin, f, [s["id"]])["results"][0]
    first = token_from(last_mail_to(vals["email"]))
    # Sending again needs an explicit Resend.
    again = client.post("/api/onboarding/send", json={"submission_ids": [s["id"]]}, headers=admin).json()
    assert again["queued"] == 0 and "Resend" in again["results"][0]["message"]
    res = client.post("/api/onboarding/send", json={"submission_ids": [s["id"]], "resend": True}, headers=admin)
    assert res.json()["queued"] == 1
    second = token_from(last_mail_to(vals["email"]))
    assert second != first
    assert client.post("/api/auth/activation/check", json={"token": first}).status_code == 404   # replaced
    # Links expire (72 hours by default).
    with SessionLocal() as db:
        row = db.scalar(select(AccountActivation).where(AccountActivation.user_id == r["user_id"],
                                                        AccountActivation.revoked_at.is_(None)))
        later = row.expires_at + timedelta(minutes=1)
    from app.utils import to_local
    freeze(to_local(later).strftime("%Y-%m-%d %H:%M"))
    gone = client.post("/api/auth/activation/check", json={"token": second})
    assert gone.status_code == 410 and gone.json()["reason"] == "expired"


def test_email_failure_never_blocks_approval_and_can_be_retried(client, admin, monkeypatch):
    s_ = get_settings()
    monkeypatch.setattr(s_, "mail_provider", "none")
    f, s, vals = new_employee(client, admin)
    out = approve(client, admin, f, [s["id"]])
    r = out["results"][0]
    assert r["status"] == "approved"                             # the account exists
    with SessionLocal() as db:
        d = db.scalar(select(CredentialDelivery).where(CredentialDelivery.user_id == r["user_id"]))
        assert d.status == "failed" and "not configured" in d.last_error and d.open_key is None
        # The activation link created for the failed e-mail was revoked (it was never delivered).
        assert all(a.revoked_at for a in db.scalars(select(AccountActivation)
                                                    .where(AccountActivation.user_id == r["user_id"])))
        did = d.id
    people = client.get(f"/api/onboarding/forms/{f['id']}/people", headers=admin).json()
    row = next(p for p in people if p["submission_id"] == s["id"])
    assert row["email_delivery"]["status"] == "failed" and row["activation"]["status"] == "link_expired"
    monkeypatch.setattr(s_, "mail_provider", "outbox")
    rt = client.post(f"/api/onboarding/deliveries/{did}/retry", headers=admin)
    assert rt.status_code == 200
    assert last_mail_to(vals["email"])
    hist = client.get("/api/onboarding/deliveries", params={"user_id": r["user_id"]}, headers=admin).json()
    assert [h["status"] for h in hist][:2] == ["sent", "failed"] and hist[0]["kind"] == "retry"
    # A delivery that is not failed cannot be retried.
    assert client.post(f"/api/onboarding/deliveries/{hist[0]['id']}/retry", headers=admin).status_code == 409


def test_transient_errors_are_retried_then_reported(monkeypatch):
    calls = []

    def flaky(msg):
        calls.append(1)
        if len(calls) < 3:
            raise mailer.MailError("Could not reach Gmail (ConnectError).", retryable=True)
        return mailer.Sent("outbox", "x")
    monkeypatch.setitem(mailer.__dict__, "_send_outbox", flaky)
    out = mailer.send(mailer.Mail(to="a@b.example", subject="s", text="t"), sleep=lambda s: None)
    assert out.ref == "x" and len(calls) == 3
    calls.clear()
    monkeypatch.setitem(mailer.__dict__, "_send_outbox",
                        lambda m: (_ for _ in ()).throw(mailer.MailError("Refused.", retryable=False)))
    with pytest.raises(mailer.MailError):
        mailer.send(mailer.Mail(to="a@b.example", subject="s", text="t"), sleep=lambda s: None)


def test_test_mode_allowlist(client, admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "mail_allowed_recipients", "tester@intelliscan.test,@qa.example")
    assert client.post("/api/onboarding/test-email", json={"to": "someone@corp.example"}, headers=admin).status_code == 502
    assert client.post("/api/onboarding/test-email", json={"to": "x@qa.example"}, headers=admin).status_code == 200
    f, s, vals = new_employee(client, admin)                     # a "real" address outside the list
    r = approve(client, admin, f, [s["id"]])["results"][0]
    with SessionLocal() as db:
        d = db.scalar(select(CredentialDelivery).where(CredentialDelivery.user_id == r["user_id"]))
        assert d.status == "failed" and "Test mode" in d.last_error


def test_duplicate_open_delivery_is_refused(client, admin):
    f, s, vals = new_employee(client, admin)
    client.put("/api/onboarding/settings", json={"auto_email": False}, headers=admin)
    try:
        approve(client, admin, f, [s["id"]])
        with SessionLocal() as db:
            u = db.get(User, db.scalar(select(User.id).where(User.email == vals["email"])))
            delivery.queue(db, u, kind="manual", requested_by=None)
            db.commit()
            with pytest.raises(Exception) as exc:
                delivery.queue(db, u, kind="manual", requested_by=None)
            assert "already being sent" in str(exc.value.detail)
            db.rollback()
            d = db.scalar(select(CredentialDelivery).where(CredentialDelivery.user_id == u.id))
            delivery.process(db, d.id, "https://intelliscan.test")
            assert db.get(CredentialDelivery, d.id).status == "sent"
            # A second process() call cannot send it again (compare-and-swap on the status).
            delivery.process(db, d.id, "https://intelliscan.test")
            assert db.get(CredentialDelivery, d.id).attempts == 1
    finally:
        client.put("/api/onboarding/settings", json={"auto_email": True}, headers=admin)


def test_admin_only(client, employee, trainer, intern):
    for h in (employee, trainer, intern):
        assert client.get("/api/onboarding/settings", headers=h).status_code == 403
        assert client.post("/api/onboarding/send", json={"submission_ids": [1]}, headers=h).status_code == 403
        assert client.get("/api/onboarding/deliveries", headers=h).status_code == 403


def test_copy_link_any_outstanding_link_revokes_the_others(client, admin):
    f, s, vals = new_employee(client, admin)
    r = approve(client, admin, f, [s["id"]])["results"][0]
    mailed = token_from(last_mail_to(vals["email"]))
    link = client.post("/api/onboarding/activation-link", json={"submission_id": s["id"]}, headers=admin).json()
    tok = link["link"].split("#", 1)[1]
    assert client.post("/api/auth/activate", json={"token": tok, "password": "Welcome#2026x"}).status_code == 200
    assert client.post("/api/auth/activation/check", json={"token": mailed}).status_code == 404
    # Once active, no new links.
    assert client.post(f"/api/onboarding/accounts/{r['user_id']}/activation-link", headers=admin).status_code == 409


def test_no_whatsapp_endpoint(client, admin):
    assert client.post("/api/onboarding/whatsapp", json={"submission_id": 1}, headers=admin).status_code in (404, 405)


def test_permanent_account_management(client, admin):
    f, s, vals = new_employee(client, admin)
    r = approve(client, admin, f, [s["id"]])["results"][0]
    uid = r["user_id"]
    acc = client.get(f"/api/onboarding/accounts/{uid}", headers=admin).json()
    assert acc["code"] == r["code"] and acc["username"] == r["username"] and acc["email"] == vals["email"]
    assert acc["activation"]["status"] == "link_sent" and acc["deliveries"][0]["status"] == "sent"
    with SessionLocal() as db:
        before = db.get(User, uid).password_hash
    # Viewing and downloading never changes the password.
    slip = client.get(f"/api/onboarding/accounts/{uid}/credential-slip.pdf", headers=admin)
    card = client.get(f"/api/onboarding/accounts/{uid}/id-card.pdf", headers=admin)
    assert slip.status_code == 200 and slip.content[:4] == b"%PDF" and slip.headers["cache-control"] == "no-store"
    assert card.status_code == 200 and card.content[:4] == b"%PDF"
    with SessionLocal() as db:
        assert db.get(User, uid).password_hash == before
    # Send again needs Resend; Resend sends a fresh link and revokes the older one.
    first = token_from(last_mail_to(vals["email"]))
    assert client.post(f"/api/onboarding/accounts/{uid}/send", json={}, headers=admin).status_code == 409
    rs = client.post(f"/api/onboarding/accounts/{uid}/send", json={"resend": True}, headers=admin)
    assert rs.status_code == 200
    second = token_from(last_mail_to(vals["email"]))
    assert second != first and client.post("/api/auth/activation/check", json={"token": first}).status_code == 404
    hist = client.get(f"/api/onboarding/accounts/{uid}", headers=admin).json()["deliveries"]
    assert [h["kind"] for h in hist[:2]] == ["resend", "auto"]
    # A new temporary password: shown once with its slip, old links stop working, first-login change required.
    tp = client.post(f"/api/onboarding/accounts/{uid}/temporary-password", headers=admin).json()
    assert len(tp["temp_password"]) >= 10 and base64.b64decode(tp["slip_pdf"])[:4] == b"%PDF"
    assert client.post("/api/auth/activation/check", json={"token": second}).status_code == 404
    h = login(client, r["username"], tp["temp_password"])
    assert client.get("/api/auth/me", headers=h).json()["must_change_password"] is True
    acc = client.get(f"/api/onboarding/accounts/{uid}", headers=admin).json()
    assert acc["activation"]["status"] == "temporary_password"
    with SessionLocal() as db:
        logs = " ".join(f"{a.summary} {a.details}" for a in db.scalars(select(ActivityLog)))
        assert tp["temp_password"] not in logs and second not in logs
    # Never on the administrator's own account; never for non-admins.
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.post(f"/api/onboarding/accounts/{me['id']}/temporary-password", headers=admin).status_code in (400, 404)


def test_account_endpoints_admin_only(client, admin, employee):
    me = client.get("/api/auth/me", headers=employee).json()
    for path in (f"/api/onboarding/accounts/{me['id']}", f"/api/onboarding/accounts/{me['id']}/credential-slip.pdf"):
        assert client.get(path, headers=employee).status_code == 403
    assert client.post(f"/api/onboarding/accounts/{me['id']}/temporary-password", headers=employee).status_code == 403


# --------------------------------------------------------------------------- Date of Joining, Blood Group
def test_joining_date_required_and_correctable(client, admin):
    f = make_form(client, admin)
    pub = client.get(f"/api/public/forms/{f['link'].rsplit('/', 1)[-1]}").json()["fields"]
    doj = next(x for x in pub if x["key"] == "joining_date")
    bg = next(x for x in pub if x["key"] == "blood_group")
    assert doj["required"] and doj["type"] == "date"
    assert bg["type"] == "select" and not bg["required"] and "Prefer not to disclose" in bg["options"]
    r = submit(client, f, emp_values(tag(), joining_date=""))
    assert r.status_code == 422 and any(e["field"] == "joining_date" for e in r.json()["errors"])
    assert submit(client, f, emp_values(tag(), blood_group="Z+")).status_code == 422
    # An uploaded file without the column is accepted but flagged; approval waits until the admin adds the date.
    t = tag()
    data = f"Full Name,Email Address,Designation,Department\nFile {t},file.{t}@corp.example,Dev,Eng\n"
    client.post(f"/api/collect/forms/{f['id']}/upload", headers=admin,
                files={"file": ("e.csv", data.encode(), "text/csv")})
    s = next(x for x in subs(client, admin, f) if x["values"]["email"] == f"file.{t}@corp.example")
    assert any(e["field"] == "joining_date" for e in s["errors"])
    assert approve(client, admin, f, [s["id"]])["results"][0]["status"] == "blocked"
    fixed = client.patch(f"/api/collect/submissions/{s['id']}", json={"values": {"joining_date": "2026-03-02"}},
                         headers=admin).json()
    assert not fixed["errors"]
    assert approve(client, admin, f, [s["id"]])["results"][0]["status"] == "approved"


def test_blood_group_is_confidential(client, admin, employee):
    f, s, vals = new_employee(client, admin, blood_group="AB-")
    r = approve(client, admin, f, [s["id"]])["results"][0]
    with SessionLocal() as db:
        e = db.scalar(select(Employee).where(Employee.employee_code == r["code"]))
        eid, token = e.id, e.qr_token
    assert client.get(f"/api/employees/{eid}", headers=admin).json()["blood_group"] == "AB-"
    assert "AB-" not in client.get(f"/api/public/employees/{token}").text            # public QR profile
    assert client.get(f"/api/employees/{eid}", headers=employee).status_code == 403   # other employees
    upd = client.patch(f"/api/employees/{eid}", json={"blood_group": "o negative"}, headers=admin)
    assert upd.status_code == 200 and upd.json()["blood_group"] == "O-"
    assert client.patch(f"/api/employees/{eid}", json={"blood_group": "X"}, headers=admin).status_code == 422
    with SessionLocal() as db:
        logs = " ".join(str(a.details) for a in db.scalars(select(ActivityLog).where(ActivityLog.action == "employee.updated")))
        assert "O-" not in logs


@pytest.mark.parametrize("raw,out", [("A+", "A+"), ("ab -ve", "AB-"), ("O positive", "O+"), ("b neg", "B-"),
                                     ("unknown", "Unknown"), ("Prefer not to say", "Prefer not to disclose"),
                                     ("", None)])
def test_blood_group_spellings(raw, out):
    assert parse_blood_group(raw) == out


def test_interns_get_ids_and_email_too(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    v = stu_values(t)
    submit(client, f, v)
    s = subs(client, admin, f)[0]
    r = approve(client, admin, f, [s["id"]])["results"][0]
    assert r["code"].startswith("AISINT") and r["username"] == r["code"].lower()
    m = last_mail_to(v["email"])
    text = body_text(m)
    assert "Intern ID" in text and r["code"] in text and r["username"] in text
    # One e-mail: emerald intern ID card PDF + credential slip PDF + a single-use activation link, and no password.
    atts = {p.get_filename(): p.get_content() for p in m.iter_attachments()}
    assert sorted(n.split("_")[-1] for n in atts) == ["ID-card.pdf", "credentials.pdf"]
    assert all(n.startswith(r["code"]) and b[:4] == b"%PDF" for n, b in atts.items())
    token = token_from(m)
    assert not re.search(r"(?i)temporary password\s*[:=]|password\s*:\s*\S{6,}", text)
    for b in atts.values():
        assert b"Temporary password" not in b
    with SessionLocal() as db:
        u = db.get(User, r["user_id"])
        assert u.role == "intern" and not u.must_change_password
    assert client.post("/api/auth/activate", json={"token": token, "password": "Intern#Pass2026"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": r["username"], "password": "Intern#Pass2026"}).status_code == 200
    assert client.post("/api/auth/activate", json={"token": token, "password": "Other#Pass2026"}).status_code == 410


# --------------------------------------------------------------------------- Gmail API transport (mocked HTTP)
def test_gmail_api_transport(monkeypatch):
    s = get_settings()
    for k, v in {"mail_provider": "gmail_api", "gmail_client_id": "cid", "gmail_client_secret": "csecret",
                 "gmail_refresh_token": "rtoken", "mail_from": "sender@gmail.example"}.items():
        monkeypatch.setattr(s, k, v)
    mailer._token.update(value=None, expires=0)
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at-1", "expires_in": 3600})
        if len([r for r in seen if r.url.host == "gmail.googleapis.com"]) == 1:
            return httpx.Response(503, json={"error": {"message": "Backend Error"}})
        return httpx.Response(200, json={"id": "msg-123"})
    transport = httpx.MockTransport(handler)
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(*a, transport=transport, **k))
    out = mailer.send(mailer.Mail(to="x@corp.example", subject="Hi", text="Body"), sleep=lambda s: None)
    assert out.provider == "gmail_api" and out.ref == "msg-123"
    send_req = [r for r in seen if r.url.host == "gmail.googleapis.com"][-1]
    assert send_req.headers["Authorization"] == "Bearer at-1" and b'"raw"' in send_req.content
    # Revoked authorisation: a clear message, no secret in it.
    mailer._token.update(value=None, expires=0)

    def revoked(req):
        return httpx.Response(400, json={"error": "invalid_grant"})
    transport2 = httpx.MockTransport(revoked)
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(*a, transport=transport2, **k))
    with pytest.raises(mailer.MailError) as exc:
        mailer.send(mailer.Mail(to="x@corp.example", subject="Hi", text="Body"), sleep=lambda s: None)
    assert "authorisation" in exc.value.message and "rtoken" not in exc.value.message and "csecret" not in exc.value.message
    mailer._token.update(value=None, expires=0)


def test_gmail_auth_error_is_reported_to_admins(client, admin, monkeypatch):
    monkeypatch.setenv("MAIL_PROVIDER", "gmail_api")
    for k, v in (("MAIL_FROM", "sender@example.test"), ("GMAIL_CLIENT_ID", "id"), ("GMAIL_CLIENT_SECRET", "s3cret"),
                 ("GMAIL_REFRESH_TOKEN", "r3fresh")):
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    monkeypatch.setitem(mailer._token, "value", None)
    real = httpx.Client
    def fake(*a, **kw):
        kw["transport"] = httpx.MockTransport(lambda req: httpx.Response(400, json={"error": "invalid_grant"}))
        return real(*a, **kw)
    monkeypatch.setattr(mailer.httpx, "Client", fake)
    try:
        r = client.post("/api/onboarding/mail-check", headers=admin).json()
        assert r["ok"] is False and "no longer valid" in r["message"] and "In production" in r["message"]
        assert r["mail"]["healthy"] is False and r["mail"]["auth_error"]
        assert "r3fresh" not in str(r) and "s3cret" not in str(r)
    finally:
        mailer._auth.update(error=None, error_at=None, ok_at=None)
        get_settings.cache_clear()
