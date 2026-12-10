"""Collect & Share Details: forms, public submissions, privacy, duplicates, approval, roles, identities, exports."""
import csv
import io
import time
import zipfile
from datetime import datetime, timedelta, timezone
from itertools import count

import openpyxl
import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import ActivityLog, Employee, FormSubmission, InternProfile, User
from app.services import collect as col

from .conftest import login

_seq = count(1)


@pytest.fixture(autouse=True)
def _fresh_throttle():
    col.submit_throttle.reset()
    yield
    col.submit_throttle.reset()


def tag():
    return f"c{next(_seq)}x{int(time.time() * 1000) % 1000000}"


def make_form(client, admin, audience="employee", **over):
    body = {"audience": audience, "title": f"Onboarding {tag()}", **over}
    r = client.post("/api/collect/forms", json=body, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def token_of(form):
    return form["link"].rsplit("/", 1)[-1]


def phone(t):
    return "+91 9" + str(abs(hash(t)) % 10**9).zfill(9)


def emp_values(t, **over):
    return {"full_name": f"Asha {t}", "email": f"asha.{t}@corp.example", "phone": phone(t),
            "designation": "Analyst", "department": "Finance", "branch": "Pune", "joining_date": "2026-02-01", **over}


def stu_values(t, **over):
    return {"full_name": f"Ravi {t}", "email": f"ravi.{t}@college.example", "phone": phone(t),
            "program": "B.Tech Computer Science", "batch": "2026", "institution": "City College",
            "roll_number": f"CS-{t}", "department": "Engineering", "designation": "Software Engineering Intern",
            "joining_date": "2026-12-01", "end_date": "2027-05-31", **over}


def submit(client, form, values, **extra):
    return client.post(f"/api/public/forms/{token_of(form)}/submit", json={"values": values, **extra})


def subs(client, admin, form, status=None):
    r = client.get(f"/api/collect/forms/{form['id']}/submissions", params={"status": status} if status else None,
                   headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------------------------- access
def test_admin_only(client, employee, trainer, intern):
    for h in (employee, trainer, intern):
        assert client.get("/api/collect/forms", headers=h).status_code == 403
        assert client.post("/api/collect/forms", json={"audience": "employee", "title": "Hack"},
                           headers=h).status_code == 403
    assert client.get("/api/collect/forms").status_code == 401
    assert client.get("/api/collect/templates/intern.xlsx").status_code == 401


def test_templates_per_audience(client, admin):
    for audience, must in (("employee", ["Designation", "Department"]), ("intern", ["Course / Program",
                                                                                     "Roll Number"])):
        r = client.get(f"/api/collect/templates/{audience}.csv", headers=admin)
        assert r.status_code == 200
        head = next(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert all(m in head for m in must) and "Full Name" in head and "Password" not in " ".join(head)
        pub = client.get(f"/api/public/templates/{audience}.xlsx")          # blank: safe to share
        assert pub.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(pub.content))
        assert wb.sheetnames[1] == "Instructions"
        assert wb[wb.sheetnames[0]].max_row == 1                             # header only, no data
    assert client.get("/api/public/templates/admin.csv").status_code == 422


# --------------------------------------------------------------------------- public form
def test_public_form_shows_questions_only(client, admin):
    f = make_form(client, admin, "intern", field_config={"phone": "required", "batch": "hidden"})
    assert submit(client, f, stu_values(tag())).status_code == 201
    r = client.get(f"/api/public/forms/{token_of(f)}")
    assert r.status_code == 200
    d = r.json()
    assert set(d) == {"title", "description", "audience", "company", "fields", "accepting", "closed_reason",
                      "deadline", "photo"}
    keys = {x["key"]: x for x in d["fields"]}
    assert "batch" not in keys and keys["phone"]["required"] and keys["department"]["locked"]
    # Intern forms: corporate fields; the old course/program field is optional and hidden unless switched on.
    assert keys["designation"]["locked"] and keys["joining_date"]["locked"] and keys["end_date"]["required"]
    assert "program" not in keys and keys["blood_group"]["type"] == "select"
    assert "@" not in r.text                                                 # no submitted data leaks
    assert client.get("/api/public/forms/not-a-real-token").status_code == 404


def test_respondent_cannot_choose_role(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    r = submit(client, f, {**stu_values(t), "role": "admin", "is_admin": "true", "username": "root"})
    assert r.status_code == 201 and r.json()["reference"].startswith("R-")
    s = subs(client, admin, f)[0]
    assert "role" not in s["values"] and "username" not in s["values"]
    a = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    res = a["results"][0]
    assert res["status"] == "approved" and res["role"] == "intern"
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == f"ravi.{t}@college.example"))
        assert u.role == "intern"
        # Default method: no password exists until the person activates the account with the e-mailed link.
        assert "temp_password" not in res and res["credential_method"] == "activation"
        assert u.password_hash.startswith("!activation-pending:")


def test_validation_and_required_fields(client, admin):
    f = make_form(client, admin, "employee", field_config={"phone": "required", "branch": "hidden",
                                                           "full_name": "hidden"})   # locked: stays required
    assert f["field_config"]["full_name"] == "required"
    r = submit(client, f, emp_values(tag(), phone="", email="not-an-email"))
    assert r.status_code == 422
    fields = {e["field"] for e in r.json()["errors"]}
    assert {"phone", "email"} <= fields
    r = submit(client, f, emp_values(tag(), full_name="=HYPERLINK(\"x\")"))
    assert r.status_code == 422
    t = tag()
    assert submit(client, f, emp_values(t, branch="Secret branch")).status_code == 201
    s = [x for x in subs(client, admin, f) if t in x["values"]["email"]][0]
    assert s["values"]["branch"] is None                                     # hidden field is not stored


def test_honeypot_stores_nothing(client, admin):
    f = make_form(client, admin)
    r = submit(client, f, emp_values(tag()), website="http://spam.example")
    assert r.status_code == 201
    assert subs(client, admin, f) == []


def test_throttle(client, admin):
    f = make_form(client, admin)
    n = col.submit_throttle.limit
    codes = [submit(client, f, emp_values(tag())).status_code for _ in range(n + 1)]
    assert codes[:n] == [201] * n and codes[n] == 429


# --------------------------------------------------------------------------- limits & lifecycle
def test_deadline_max_close_reopen_revoke(client, admin):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    f = make_form(client, admin, deadline=past)
    assert not f["accepting"] and "deadline" in f["closed_reason"]
    assert submit(client, f, emp_values(tag())).status_code == 410

    f = make_form(client, admin, max_responses=2)
    assert [submit(client, f, emp_values(tag())).status_code for _ in range(3)] == [201, 201, 410]
    assert client.get(f"/api/public/forms/{token_of(f)}").json()["accepting"] is False

    f = make_form(client, admin)
    closed = client.post(f"/api/collect/forms/{f['id']}/close", headers=admin).json()
    assert closed["status"] == "closed"
    assert submit(client, f, emp_values(tag())).status_code == 410
    client.post(f"/api/collect/forms/{f['id']}/reopen", headers=admin)
    assert submit(client, f, emp_values(tag())).status_code == 201

    new = client.post(f"/api/collect/forms/{f['id']}/revoke", headers=admin).json()
    assert new["link"] != f["link"] and new["revocations"] == 1
    assert submit(client, f, emp_values(tag())).status_code == 404           # old link is dead
    assert client.get(f"/api/public/forms/{token_of(f)}").status_code == 404
    assert submit(client, new, emp_values(tag())).status_code == 201


def test_google_form_link_rules(client, admin):
    edit = "https://docs.google.com/forms/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit"
    r = client.post("/api/collect/forms", json={"audience": "employee", "title": "With Google",
                                                "google_form_url": edit}, headers=admin)
    assert r.status_code == 422 and "editor" in r.json()["detail"]
    for ok in ("https://docs.google.com/forms/d/e/1FAIpQLSdAbCdEfGhIjKlMn0123456789/viewform",
               "https://forms.gle/AbCdEf123"):
        f = make_form(client, admin, google_form_url=ok)
        assert f["google_form_url"] == ok
        png = client.get(f"/api/collect/forms/{f['id']}/qr.png?target=google", headers=admin)
        assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get(f"/api/collect/forms/{f['id']}/qr.png", headers=admin).status_code == 200
    plain = make_form(client, admin)
    assert client.get(f"/api/collect/forms/{plain['id']}/qr.png?target=google", headers=admin).status_code == 404


# --------------------------------------------------------------------------- duplicates & approval
def test_duplicates_flagged_and_approval_blocked(client, admin):
    f = make_form(client, admin)
    t = tag()
    assert submit(client, f, emp_values(t)).status_code == 201
    assert submit(client, f, emp_values(t, full_name="Asha Again")).status_code == 201   # same e-mail + phone
    assert submit(client, f, emp_values(tag(), email="employee@company.example")).status_code == 201
    rows = subs(client, admin, f)
    again = next(s for s in rows if s["values"]["full_name"] == "Asha Again")
    assert again["duplicates"] and "Same e-mail and phone number" in again["duplicates"][0]["message"]
    assert client.get(f"/api/collect/forms/{f['id']}", headers=admin).json()["counts"]["flagged"] >= 2

    # Both copies in one batch: exactly one is approved, the other stays pending with the reason.
    pair = [s["id"] for s in rows if s["values"]["email"] == f"asha.{t}@corp.example"]
    out = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": pair}, headers=admin).json()
    assert sorted(r["status"] for r in out["results"]) == ["approved", "blocked"]
    # Approving the leftover later is refused: the account exists now. Nothing is overwritten.
    left = next(r for r in out["results"] if r["status"] == "blocked")["id"]
    again = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [left]}, headers=admin).json()
    assert again["results"][0]["status"] == "blocked" and "already exists" in again["results"][0]["message"]
    with SessionLocal() as db:
        assert db.get(FormSubmission, left).status == "pending"
        assert len(db.scalars(select(User).where(User.email == f"asha.{t}@corp.example")).all()) == 1


def test_existing_account_email_is_not_overwritten(client, admin):
    with SessionLocal() as db:
        emp = db.scalar(select(Employee).where(Employee.work_email.is_not(None), Employee.user_id.is_not(None)))
        before = (emp.id, emp.full_name, emp.designation, emp.qr_token)
    f = make_form(client, admin)
    assert submit(client, f, emp_values(tag(), email=emp.work_email, full_name="Impostor Name",
                                        designation="CEO")).status_code == 201
    s = subs(client, admin, f)[0]
    assert any(d["kind"] in ("account", "employee") for d in s["duplicates"])
    r = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    assert r["results"][0]["status"] == "blocked" and r["approved"] == 0
    with SessionLocal() as db:
        e = db.get(Employee, before[0])
        assert (e.id, e.full_name, e.designation, e.qr_token) == before


@pytest.fixture
def temp_password_method(client, admin):
    """The previous behaviour (one-time temporary password shown to the administrator) is still available."""
    r = client.put("/api/onboarding/settings", json={"credential_method": "temporary_password"}, headers=admin)
    assert r.status_code == 200, r.text
    yield
    client.put("/api/onboarding/settings", json={"credential_method": "activation"}, headers=admin)


def test_employee_approval_creates_login_and_qr(client, admin, temp_password_method):
    f = make_form(client, admin)
    t = tag()
    submit(client, f, emp_values(t))
    s = subs(client, admin, f)[0]
    out = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    r = out["results"][0]
    assert r["status"] == "approved" and r["role"] == "employee" and r["code"].startswith("AISEMP") and r["username"] == r["code"].lower()
    with SessionLocal() as db:
        e = db.scalar(select(Employee).where(Employee.employee_code == r["code"]))
        assert e.user.username == r["username"] and e.department == "Finance" and e.qr_token
    assert client.get(f"/api/public/employees/{e.qr_token}").status_code == 200
    # The temporary password works once and forces a change.
    h = login(client, r["username"], r["temp_password"])
    assert client.get("/api/auth/me", headers=h).json()["must_change_password"] is True
    # It is never shown again.
    again = subs(client, admin, f)[0]
    assert r["temp_password"] not in str(again)
    assert client.get(f"/api/collect/forms/{f['id']}/submissions", headers=admin).text.count("temp_password") == 0
    # Approving twice does nothing.
    twice = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    assert twice["results"][0]["status"] == "skipped"
    # A fresh temporary password can be issued.
    new = client.post(f"/api/collect/submissions/{s['id']}/temporary-password", headers=admin).json()
    assert new["temp_password"] != r["temp_password"] and new["code"] == r["code"]
    login(client, r["username"], new["temp_password"])


def test_intern_identity_qr_and_cards(client, admin, intern):
    f = make_form(client, admin, "intern")
    t = tag()
    submit(client, f, stu_values(t))
    s = subs(client, admin, f)[0]
    r = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    res = r["results"][0]
    assert res["code"].startswith("AISINT")
    with SessionLocal() as db:
        p = db.scalar(select(InternProfile).where(InternProfile.intern_code == res["code"]))
        token = p.qr_token
        assert p.user.role == "intern" and p.roll_number == f"CS-{t}".upper()
    pub = client.get(f"/api/public/interns/{token}")
    assert pub.status_code == 200
    body = pub.text
    assert res["code"] in body and "college.example" not in body and phone(t)[-6:] not in body and "CS-" not in body
    png = client.get(f"/api/public/qr/s/{token}.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    rs = client.post("/api/qr/resolve", json={"payload": f"https://intelliscan.test/s/{token}"}, headers=intern)
    assert rs.json()["type"] == "intern"
    cards = client.get(f"/api/collect/forms/{f['id']}/exports/id-cards.zip", headers=admin)
    names = zipfile.ZipFile(io.BytesIO(cards.content)).namelist()
    assert any(n.startswith(f"id-cards/{res['code']}") for n in names) and "id-cards-print-A4.pdf" in names
    qrs = zipfile.ZipFile(io.BytesIO(client.get(f"/api/collect/forms/{f['id']}/exports/qr.zip",
                                                headers=admin).content)).namelist()
    assert qrs == [n for n in qrs if n.startswith("qr/AISINT")] and qrs
    # Deactivated intern: the QR stops verifying.
    with SessionLocal() as db:
        db.get(InternProfile, p.id).user.is_active = False
        db.commit()
    assert client.get(f"/api/public/interns/{token}").status_code == 410


def test_reject_restore_edit(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    submit(client, f, stu_values(t, program="Bio"))
    s = subs(client, admin, f)[0]
    r = client.post(f"/api/collect/submissions/{s['id']}/reject", json={"note": "Wrong batch"}, headers=admin)
    assert r.json()["status"] == "rejected"
    assert client.post(f"/api/collect/submissions/{s['id']}/reject", json={}, headers=admin).status_code == 409
    assert client.patch(f"/api/collect/submissions/{s['id']}", json={"values": {"batch": "2027"}},
                        headers=admin).status_code == 409
    client.post(f"/api/collect/submissions/{s['id']}/restore", headers=admin)
    e = client.patch(f"/api/collect/submissions/{s['id']}", json={"values": {"batch": "2027", "role": "admin",
                                                                             "email": "bad"}}, headers=admin).json()
    assert e["values"]["batch"] == "2027" and "role" not in e["values"] and e["errors"]
    e = client.patch(f"/api/collect/submissions/{s['id']}", json={"values": {"email": f"fixed.{t}@college.example"}},
                     headers=admin).json()
    assert not e["errors"]
    c = client.get(f"/api/collect/forms/{f['id']}", headers=admin).json()["counts"]
    assert (c["received"], c["pending"], c["approved"], c["rejected"]) == (1, 1, 0, 0)


def test_export_is_formula_safe(client, admin):
    f = make_form(client, admin)
    submit(client, f, emp_values(tag(), designation="+SUM(A1:A9)", department="-2+3"))
    r = client.get(f"/api/collect/forms/{f['id']}/submissions.csv", headers=admin)
    text = r.content.decode("utf-8-sig")
    assert "'+SUM(A1:A9)" in text and "'-2+3" in text
    x = client.get(f"/api/collect/forms/{f['id']}/submissions.xlsx?status=pending", headers=admin)
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).active
    assert ws.max_row == 2 and all(c.data_type != "f" for row in ws.iter_rows() for c in row)


def test_upload_filled_template(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Full Name", "Email Address", "Department", "Designation", "Date of Joining",
                "Internship End Date", "Roll No", "Batch / Year"])
    w.writerow([f"Kiran {t}", f"kiran.{t}@college.example", "Finance", "Finance Intern", "01/12/2026", "31/05/2027",
                f"BB-{t}", "2026"])
    w.writerow([f"Lata {t}", "broken-email", "Finance", "Finance Intern", "01/12/2026", "31/05/2027", "", ""])
    data = buf.getvalue().encode()
    up = lambda: client.post(f"/api/collect/forms/{f['id']}/upload", headers=admin,  # noqa: E731
                             files={"file": ("interns.csv", data, "text/csv")})
    r = up().json()
    assert (r["added"], r["already_imported"]) == (2, 0)
    assert up().json()["added"] == 0                                         # same rows are not added twice
    rows = subs(client, admin, f)
    assert {s["source"] for s in rows} == {"file"} and sum(bool(s["errors"]) for s in rows) == 1
    bad = client.post(f"/api/collect/forms/{f['id']}/upload", headers=admin,
                      files={"file": ("x.csv", b"Name,Phone\nA,1\n", "text/csv")})
    assert bad.status_code == 422 and "Email Address" in bad.json()["detail"]


def test_audit_has_no_personal_details(client, admin):
    f = make_form(client, admin)
    t = tag()
    submit(client, f, emp_values(t))
    with SessionLocal() as db:
        logs = db.scalars(select(ActivityLog).where(ActivityLog.action.like("collect.%"))).all()
        assert logs and all(t not in (l.summary + str(l.details)) for l in logs)
        sub_log = [l for l in logs if l.action == "collect.submitted"]
        assert sub_log and all(l.ip_address is None for l in sub_log)


def test_delete_form_keeps_accounts(client, admin):
    f = make_form(client, admin, "intern")
    t = tag()
    submit(client, f, stu_values(t))
    s = subs(client, admin, f)[0]
    client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin)
    assert client.delete(f"/api/collect/forms/{f['id']}", headers=admin).status_code == 204
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.email == f"ravi.{t}@college.example")) is not None
        assert db.get(FormSubmission, s["id"]) is None


def test_flags_are_two_way_and_refresh(client, admin):
    f = make_form(client, admin)
    t = tag()
    submit(client, f, emp_values(t))
    submit(client, f, emp_values(t, full_name="Second Copy"))
    first, second = sorted(subs(client, admin, f), key=lambda s: s["id"])
    assert first["duplicates"] and second["duplicates"]
    client.post(f"/api/collect/submissions/{second['id']}/reject", json={}, headers=admin)
    first = next(s for s in subs(client, admin, f) if s["id"] == first["id"])
    assert first["duplicates"] == []                         # the rejected copy no longer counts


def test_google_form_responses_sync_stubbed(client, admin, monkeypatch):
    """Google is STUBBED here (no network): checks column matching of a Google Form response sheet and de-duplication."""
    from app.services import google_sheets as gs
    t = tag()
    sheet = [["Timestamp", "Full Name", "Email Address", "Department", "Designation", "Course", "Roll No",
              "What is your batch?"],
             ["12/09/2026 10:00:00", f"Gita {t}", f"gita.{t}@college.example", "HR", "HR Intern", "MBA", f"MB-{t}",
              "2026"],
             ["12/09/2026 10:05:00", f"Hari {t}", f"hari.{t}@college.example", "HR", "HR Intern", "MBA", "", "2025"]]
    monkeypatch.setattr(gs, "worksheets", lambda url: {"title": "Form responses", "sheets": [{"title": "Form Responses 1"}]})
    monkeypatch.setattr(gs, "values", lambda url, name: sheet)
    url = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/edit"
    f = make_form(client, admin, "intern", google_sheet_url=url, field_config={"program": "optional"})
    r = client.post(f"/api/collect/forms/{f['id']}/google-sync", json={}, headers=admin)
    assert r.status_code == 200, r.text
    assert (r.json()["added"], r.json()["already_imported"]) == (2, 0)
    rows = subs(client, admin, f)
    gita = next(s for s in rows if s["values"]["full_name"] == f"Gita {t}")
    assert gita["source"] == "google_form" and gita["values"]["program"] == "MBA" and gita["values"]["batch"] == "2026"
    sheet.append(["12/09/2026 11:00:00", f"Ira {t}", f"ira.{t}@college.example", "HR", "HR Intern", "MBA", "", ""])
    r = client.post(f"/api/collect/forms/{f['id']}/google-sync", json={}, headers=admin).json()
    assert (r["added"], r["already_imported"]) == (1, 2)                     # only the new response is added
    monkeypatch.setattr(gs, "worksheets", lambda url: (_ for _ in ()).throw(gs.SheetsError("not shared", 403)))
    assert client.post(f"/api/collect/forms/{f['id']}/google-sync", json={}, headers=admin).status_code == 403
