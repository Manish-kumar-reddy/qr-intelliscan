"""Bulk employee import & onboarding: parsing, mapping, validation, commit, credentials, exports, security."""
import csv
import io
import json
import time
import zipfile
from datetime import timedelta
from itertools import count

import httpx
import openpyxl
import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import ActivityLog, Employee, ImportBatch, User
from app.services import employee_import as imp
from app.services import google_sheets as gs

from .conftest import login

HEAD = ["Full Name", "Email Address", "Phone Number", "Designation", "Department", "Branch", "Joining Date",
        "Employee ID", "Username"]
_seq = count(1)


def people(n, tag=None, **over):
    tag = tag or f"t{next(_seq)}x{int(time.time() * 1000) % 100000}"
    rows = []
    for i in range(n):
        r = {"Full Name": f"Person {tag} {i:04d}", "Email Address": f"p{i}.{tag}@corp.example",
             "Phone Number": f"+91 98{i:08d}"[:16], "Designation": "Engineer", "Department": "Engineering",
             "Branch": "Hyderabad", "Joining Date": "2026-01-05", "Employee ID": "", "Username": ""}
        r.update(over)
        rows.append(r)
    return rows


def csv_bytes(rows, head=HEAD):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=head)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


def xlsx_bytes(rows, head=HEAD, sheet="Responses"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(head)
    for r in rows:
        ws.append([r.get(h, "") for h in head])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse(client, h, content, name="staff.csv", sheet=None):
    data = {"sheet": sheet} if sheet else None
    return client.post("/api/employee-import/parse", headers=h, files={"file": (name, content)}, data=data)


def records(parsed):
    idx = {c: i for i, c in enumerate(parsed["columns"])}
    out = []
    for n, r in enumerate(parsed["rows"]):
        rec = {"row": n + 2}
        for k, col in parsed["mapping"].items():
            rec[k] = r[idx[col]] if col else ""
        out.append(rec)
    return out


def run(client, h, content, name="staff.csv", actions=None, **opts):
    p = parse(client, h, content, name)
    assert p.status_code == 200, p.text
    recs = records(p.json())
    v = client.post("/api/employee-import/validate", headers=h, json={"records": recs})
    assert v.status_code == 200, v.text
    c = client.post("/api/employee-import/commit", headers=h,
                    json={"records": recs, "actions": actions or {}, "source": name.rsplit(".", 1)[-1],
                          "filename": name, **opts})
    assert c.status_code == 200, c.text
    return v.json(), c.json()


# --------------------------------------------------------------------------- sizes
@pytest.mark.parametrize("n", [1, 10, 100])
def test_import_n_employees_creates_profiles_logins_and_qr(client, admin, n):
    v, c = run(client, admin, csv_bytes(people(n)))
    assert v["summary"] == {**v["summary"], "total": n, "new": n, "invalid": 0, "ready": n}
    assert c["batch"]["created"] == n and c["batch"]["rejected"] == 0
    created = [r for r in c["results"] if r["status"] == "created"]
    assert len(created) == n and all(r["username"] and r["temp_password"] for r in created)
    with SessionLocal() as db:
        emps = db.scalars(select(Employee).where(Employee.id.in_([r["employee_id"] for r in created]))).all()
        assert len({e.qr_token for e in emps}) == n and len({e.employee_code for e in emps}) == n
        assert all(e.user and e.user.role == "employee" and e.user.must_change_password for e in emps)
        assert all(e.branch == "Hyderabad" and str(e.joined_on) == "2026-01-05" for e in emps)


def test_import_500_employees_is_fast_and_complete(client, admin):
    t0 = time.perf_counter()
    v, c = run(client, admin, csv_bytes(people(500)))
    took = time.perf_counter() - t0
    assert c["batch"]["created"] == 500 and len({r["username"] for r in c["results"]}) == 500
    assert took < 90, f"500-row import took {took:.1f}s"


# --------------------------------------------------------------------------- validation
def test_validation_reports_exact_reasons(client, admin):
    tag = f"val{next(_seq)}"
    rows = people(9, tag)
    rows[0]["Full Name"] = ""
    rows[1]["Email Address"] = "not-an-email"
    rows[2]["Phone Number"] = "12ab"
    rows[3]["Joining Date"] = "31/02/2026"
    rows[4]["Employee ID"] = "DUP-1"
    rows[5]["Employee ID"] = "DUP-1"                       # duplicate employee ID in file
    rows[6]["Email Address"] = rows[7]["Email Address"]     # duplicate e-mail in file
    rows[8]["Designation"] = "=HYPERLINK(\"http://evil\")"  # formula injection
    p = parse(client, admin, csv_bytes(rows)).json()
    v = client.post("/api/employee-import/validate", headers=admin, json={"records": records(p)}).json()
    by = {r["row"]: r for r in v["rows"]}
    msg = lambda row: " ".join(e["message"] for e in by[row]["errors"])  # noqa: E731
    assert "Full name is required" in msg(2)
    assert "valid e-mail" in msg(3)
    assert "Invalid phone" in msg(4)
    assert "Invalid date" in msg(5)
    assert by[7]["status"] == "duplicate" and "Duplicate of row 6" in msg(7)
    assert by[9]["status"] == "duplicate" and "same email address" in msg(9).lower() or "duplicate of row 8" in msg(9).lower()
    assert "formula" in msg(10)
    s = v["summary"]
    assert s["total"] == 9 and s["invalid"] == 5 and s["in_file_duplicates"] == 2 and s["ready"] == 2


def test_only_valid_rows_are_imported_and_rejected_rows_downloadable(client, admin):
    rows = people(4)
    rows[1]["Email Address"] = "bad@"
    rows[3]["Department"] = ""
    _, c = run(client, admin, csv_bytes(rows))
    b = c["batch"]
    assert (b["created"], b["rejected"]) == (2, 2)
    rej = client.get(f"/api/employee-import/batches/{b['id']}/rejected.csv", headers=admin)
    text = rej.content.decode("utf-8-sig")
    assert rej.status_code == 200 and "bad@" in text and "Department is required" in text
    x = client.get(f"/api/employee-import/batches/{b['id']}/rejected.xlsx", headers=admin)
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_missing_mandatory_columns_flag_every_row(client, admin):
    rows = [{"Name": "Solo Person", "Mail": f"solo{next(_seq)}@corp.example"}]
    p = parse(client, admin, csv_bytes(rows, ["Name", "Mail"])).json()
    assert p["mapping"]["full_name"] == "Name" and p["mapping"]["email"] == "Mail" and p["mapping"]["designation"] is None
    v = client.post("/api/employee-import/validate", headers=admin, json={"records": records(p)}).json()
    errs = " ".join(e["message"] for e in v["rows"][0]["errors"])
    assert "Designation is required" in errs and "Department is required" in errs


def test_column_mapping_aliases_and_google_form_headers(client, admin):
    head = ["Timestamp", "What is your full name?", "Email address", "Mobile", "Job Role", "Dept",
            "Work location", "Date of joining", "Employee ID (if already assigned)", "Upload your photo"]
    p = parse(client, admin, csv_bytes([], head) + b"x,y,z@corp.example,9876543210,Dev,IT,Pune,05/01/2026,,\n").json()
    m = p["mapping"]
    assert m == {"full_name": "What is your full name?", "email": "Email address", "phone": "Mobile",
                 "designation": "Job Role", "department": "Dept", "branch": "Work location",
                 "joining_date": "Date of joining", "blood_group": None,
                 "employee_id": "Employee ID (if already assigned)", "username": None,
                 "photo_url": "Upload your photo"}


def test_dates_numbers_and_excel_cells(client, admin):
    assert str(imp.parse_date("05/01/2026")) == "2026-01-05"            # DMY default
    assert str(imp.parse_date("05/01/2026", "MDY")) == "2026-05-01"
    assert str(imp.parse_date("25/12/2025")) == "2025-12-25"
    assert str(imp.parse_date("12/25/2025")) == "2025-12-25"            # unambiguous month/day
    assert str(imp.parse_date("5 Jan 2026")) == "2026-01-05"
    assert str(imp.parse_date("46027")) == "2026-01-05"                 # Excel serial
    with pytest.raises(ValueError):
        imp.parse_date("2026-13-40")
    assert imp.parse_phone("'+91 98765 43210") == "+91 98765 43210"


# --------------------------------------------------------------------------- files
def test_csv_and_xlsx_produce_the_same_preview(client, admin):
    rows = people(3)
    a = parse(client, admin, csv_bytes(rows)).json()
    b = parse(client, admin, xlsx_bytes(rows), "staff.xlsx").json()
    assert a["rows"] == b["rows"] and a["mapping"] == b["mapping"] and b["sheet"] == "Responses"


def test_xlsx_import_with_real_dates_and_numbers(client, admin):
    from datetime import datetime
    tag = f"x{next(_seq)}"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name", "Email", "Mobile", "Job Role", "Department", "Joining Date"])
    ws.append([f"Excel {tag}", f"{tag}@corp.example", 9876543210, "Analyst", "Finance", datetime(2026, 3, 9)])
    buf = io.BytesIO()
    wb.save(buf)
    v, c = run(client, admin, buf.getvalue(), "hr.xlsx")
    vals = v["rows"][0]["values"]
    assert vals["phone"] == "9876543210" and vals["joining_date"] == "2026-03-09"
    assert c["batch"]["created"] == 1


@pytest.mark.parametrize("name,content,needle", [
    ("staff.xls", b"\xd0\xcf\x11\xe0" + b"0" * 100, "not supported"),
    ("staff.xlsx", b"just text", "not a valid .xlsx"),
    ("staff.xlsx", b"PK\x03\x04garbage", "corrupted"),
    ("staff.pdf", b"%PDF-1.4", "Unsupported file type"),
    ("staff.csv", b"", "empty"),
    ("staff.csv", b"\x00\x01\x02\x00binary\x00", "does not look like a CSV"),
    ("staff.csv", b"Full Name,Email\n", "no employee rows"),
])
def test_malformed_files_are_rejected(client, admin, name, content, needle):
    r = parse(client, admin, content, name)
    assert r.status_code == 422 and needle in r.json()["detail"], r.text


def test_size_and_row_limits(client, admin):
    big = csv_bytes(people(imp.MAX_ROWS + 1, "lim"))
    r = parse(client, admin, big)
    assert r.status_code == 422 and "at most 1000" in r.json()["detail"]
    r = parse(client, admin, b"a" * (imp.MAX_BYTES + 10))
    assert r.status_code == 422 and "5 MB" in r.json()["detail"]


def test_templates_download_and_reimport(client, admin):
    c = client.get("/api/employee-import/template.csv", headers=admin)
    assert c.status_code == 200 and "Full Name" in c.content.decode("utf-8-sig")
    x = client.get("/api/employee-import/template.xlsx", headers=admin)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Employees", "Instructions"]
    assert [c.value for c in wb["Employees"][1]][:2] == ["Full Name", "Email Address"]
    assert any(r[1].value == "Mandatory" for r in wb["Instructions"].iter_rows(min_row=2))
    p = parse(client, admin, x.content, "template.xlsx").json()
    assert p["sheet"] == "Employees" and len(p["rows"]) == 3 and all(p["mapping"][k] for k in imp.REQUIRED)


# --------------------------------------------------------------------------- duplicates & existing records
def test_reimporting_the_same_file_creates_no_duplicates(client, admin):
    data = csv_bytes(people(5))
    _, first = run(client, admin, data)
    v, again = run(client, admin, data)
    assert v["summary"]["existing"] == 5 and v["summary"]["ready"] == 0
    assert again["batch"]["created"] == 0 and again["batch"]["skipped"] == 5
    with SessionLocal() as db:
        emails = [r["email"] for r in first["results"]]
        assert db.query(Employee).filter(Employee.work_email.in_(emails)).count() == 5


def test_existing_employee_update_preserves_id_qr_and_credentials(client, admin):
    rows = people(1)
    _, c = run(client, admin, csv_bytes(rows))
    r0 = c["results"][0]
    with SessionLocal() as db:
        e = db.get(Employee, r0["employee_id"])
        token, code, pw_hash = e.qr_token, e.employee_code, e.user.password_hash
    rows[0].update({"Designation": "Lead Engineer", "Branch": "Pune", "Phone Number": ""})
    _, c2 = run(client, admin, csv_bytes(rows), actions={"2": "update"})
    assert c2["results"][0]["status"] == "updated" and c2["batch"]["updated"] == 1
    with SessionLocal() as db:
        e = db.get(Employee, r0["employee_id"])
        assert (e.designation, e.branch) == ("Lead Engineer", "Pune")
        assert e.work_phone                      # empty cell never erases data
        assert (e.qr_token, e.employee_code, e.user.password_hash) == (token, code, pw_hash)


def test_existing_employee_without_login_gets_linked_account(client, admin, freeze):
    tag = f"link{next(_seq)}"
    made = client.post("/api/employees", headers=admin, json={
        "full_name": f"Legacy {tag}", "designation": "Clerk", "department": "Admin",
        "work_email": f"{tag}@corp.example"}).json()
    rows = [{"Full Name": f"Legacy {tag}", "Email Address": f"{tag}@corp.example", "Designation": "Clerk",
             "Department": "Admin", "Employee ID": made["employee_code"]}]
    v, c = run(client, admin, csv_bytes(rows, list(rows[0])), actions={"2": "link"})
    row = v["rows"][0]
    assert row["status"] == "existing" and set(row["actions"]) == {"skip", "update", "link", "update_link"}
    res = c["results"][0]
    assert res["status"] == "linked" and res["employee_code"] == made["employee_code"] and res["temp_password"]
    with SessionLocal() as db:
        e = db.get(Employee, made["id"])
        assert e.qr_token == made["qr_token"] and e.user.username == res["username"]
        assert db.query(Employee).filter(Employee.work_email == f"{tag}@corp.example").count() == 1
    # A second link attempt is not offered any more.
    v2 = client.post("/api/employee-import/validate", headers=admin, json={"records": [
        {"row": 2, "full_name": f"Legacy {tag}", "email": f"{tag}@corp.example", "designation": "Clerk",
         "department": "Admin"}]}).json()
    assert v2["rows"][0]["actions"] == ["skip", "update"]


def test_email_of_a_non_employee_login_is_rejected(client, admin):
    r = client.post("/api/employee-import/validate", headers=admin, json={"records": [
        {"row": 2, "full_name": "Fake Trainer", "email": "trainer@qrintelliscan.local", "designation": "X1",
         "department": "Y1"}]}).json()
    trainer_email = None
    with SessionLocal() as db:
        trainer_email = db.scalar(select(User.email).where(User.username == "trainer"))
    if trainer_email:
        r = client.post("/api/employee-import/validate", headers=admin, json={"records": [
            {"row": 2, "full_name": "Fake Trainer", "email": trainer_email, "designation": "X1",
             "department": "Y1"}]}).json()
        assert r["rows"][0]["status"] == "invalid" and "login" in r["rows"][0]["errors"][0]["message"]


def test_taken_username_and_employee_id_conflicts(client, admin):
    r = client.post("/api/employee-import/validate", headers=admin, json={"records": [
        {"row": 2, "full_name": "New Person", "email": f"np{next(_seq)}@corp.example", "designation": "Dev",
         "department": "IT", "username": "admin"}]}).json()
    assert r["rows"][0]["status"] == "invalid" and "already taken" in r["rows"][0]["errors"][0]["message"]


# --------------------------------------------------------------------------- credentials & login
def test_generated_credentials_force_password_change(client, admin):
    _, c = run(client, admin, csv_bytes(people(1)))
    res = c["results"][0]
    r = client.post("/api/auth/login", json={"username": res["username"], "password": res["temp_password"]})
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    blocked = client.get("/api/employees/me", headers=h)
    assert blocked.status_code == 403 and blocked.json()["reason"] == "password_change_required"
    assert client.get("/api/auth/me", headers=h).status_code == 200
    ch = client.post("/api/auth/change-password", headers=h,
                     json={"current_password": res["temp_password"], "new_password": "N3w-Secure-Pass!"})
    assert ch.status_code == 200
    h2 = {"Authorization": f"Bearer {ch.json()['access_token']}"}
    me = client.get("/api/employees/me", headers=h2)
    assert me.status_code == 200 and me.json()["employee_code"] == res["employee_code"]


def test_plaintext_password_never_stored(client, admin):
    _, c = run(client, admin, csv_bytes(people(2)))
    pws = [r["temp_password"] for r in c["results"]]
    with SessionLocal() as db:
        b = db.get(ImportBatch, c["batch"]["id"])
        blob = json.dumps(b.results) + json.dumps(b.rejected_rows)
        logs = " ".join(json.dumps(a.details or {}) + a.summary for a in db.scalars(select(ActivityLog)))
        hashes = [u.password_hash for u in db.scalars(select(User).where(User.username.in_(
            [r["username"] for r in c["results"]])))]
    assert not any(p in blob or p in logs for p in pws)
    assert all(h.startswith("$2") for h in hashes)
    detail = client.get(f"/api/employee-import/batches/{c['batch']['id']}", headers=admin).text
    assert not any(p in detail for p in pws) and "temp_password" not in detail


def test_temp_password_expires_and_can_be_reissued(client, admin):
    _, c = run(client, admin, csv_bytes(people(1)))
    res = c["results"][0]
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == res["username"]))
        u.temp_password_expires_at = u.temp_password_expires_at - timedelta(days=30)
        db.commit()
    r = client.post("/api/auth/login", json={"username": res["username"], "password": res["temp_password"]})
    assert r.status_code == 403 and r.json()["reason"] == "temporary_password_expired"
    new = client.post(f"/api/employee-import/employees/{res['employee_id']}/temporary-password", headers=admin).json()
    assert new["temp_password"] != res["temp_password"]
    assert client.post("/api/auth/login", json={"username": res["username"],
                                                "password": new["temp_password"]}).status_code == 200


def test_imported_employee_qr_scan_marks_attendance(client, admin, freeze):
    office = client.post("/api/attendance/offices", headers=admin,
                         json={"name": "Import HQ", "latitude": 17.4435, "longitude": 78.3772, "radius_m": 150}).json()
    try:
        _, c = run(client, admin, csv_bytes(people(1)))
        res = c["results"][0]
        tok = client.post("/api/auth/login", json={"username": res["username"],
                                                   "password": res["temp_password"]}).json()["access_token"]
        tok = client.post("/api/auth/change-password", headers={"Authorization": f"Bearer {tok}"},
                          json={"current_password": res["temp_password"], "new_password": "Att3nd-Pass!x"}
                          ).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        qr = client.get("/api/employees/me", headers=h).json()["qr_url"]
        freeze("2026-12-07 10:05")
        r = client.post("/api/attendance/scan", headers=h, json={"qr_payload": qr, "latitude": 17.4435,
                                                                  "longitude": 78.3772, "accuracy": 10})
        assert r.status_code == 200, r.text
        pub = client.get(f"/api/public/employees/{qr.rsplit('/', 1)[-1]}")
        assert pub.status_code == 200 and res["full_name"] in pub.text
    finally:
        client.delete(f"/api/attendance/offices/{office['id']}", headers=admin)


# --------------------------------------------------------------------------- exports & history
def test_bulk_exports_history_and_audit(client, admin):
    _, c = run(client, admin, csv_bytes(people(3)), "batch.csv")
    bid = c["batch"]["id"]
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/employee-import/exports/qr.zip?batch_id={bid}", headers=admin).content))
    assert len([n for n in z.namelist() if n.endswith(".png")]) == 3
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/employee-import/exports/id-cards.zip?batch_id={bid}",
                                              headers=admin).content))
    names = z.namelist()
    assert len([n for n in names if n.endswith(".png")]) == 3 and "id-cards-print-A4.pdf" in names
    assert z.read("id-cards-print-A4.pdf")[:4] == b"%PDF"
    s = client.get(f"/api/employee-import/batches/{bid}/summary.csv", headers=admin).content.decode("utf-8-sig")
    assert sum(1 for line in s.splitlines() if ",created," in line) == 3
    hist = client.get("/api/employee-import/batches", headers=admin).json()
    h0 = next(b for b in hist if b["id"] == bid)
    assert h0["by"] and h0["created"] == 3 and h0["filename"] == "batch.csv" and h0["source"] == "csv"
    with SessionLocal() as db:
        assert db.scalar(select(ActivityLog).where(ActivityLog.action == "employee.bulk_import",
                                                   ActivityLog.entity_id == str(bid)))


def test_exports_neutralise_formulas(client, admin):
    tag = f"f{next(_seq)}"
    client.post("/api/employees", headers=admin, json={"full_name": f"Formula {tag}", "designation": "=1+1",
                                                       "department": "@SUM(A1)", "work_email": f"{tag}@corp.example"})
    text = client.get("/api/employee-import/exports/directory.csv", headers=admin).content.decode("utf-8-sig")
    line = next(l for l in text.splitlines() if f",Formula {tag}," in l)   # exact name (tags can occur in QR tokens)
    assert ",'=1+1," in line and ",'@SUM(A1)," in line
    x = client.get("/api/employee-import/exports/directory.xlsx", headers=admin).content
    ws = openpyxl.load_workbook(io.BytesIO(x)).active
    row = next(r for r in ws.iter_rows() if r[1].value == f"Formula {tag}")
    assert row[4].value == "=1+1" and row[4].data_type == "s"           # stored as text, never a formula


def test_headcount_stays_consistent(client, admin):
    before = client.get("/api/company", headers=admin).json()
    _, c = run(client, admin, csv_bytes(people(2)))
    after = client.get("/api/company", headers=admin).json()
    assert after["registered_headcount"] == before["registered_headcount"] + 2 == c["headcount"]
    if after.get("reported_headcount") is not None:
        assert after["reported_headcount"] >= after["registered_headcount"]


def test_commit_rolls_back_on_failure(client, admin, monkeypatch):
    rows = people(3)
    p = parse(client, admin, csv_bytes(rows)).json()
    calls = {"n": 0}

    def boom(pws):
        raise RuntimeError("disk full")
    monkeypatch.setattr(imp, "hash_many", boom)
    r = client.post("/api/employee-import/commit", headers=admin, json={"records": records(p)})
    assert r.status_code == 500 and "rolled back" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Employee).filter(Employee.work_email == rows[0]["Email Address"]).count() == 0
    assert calls["n"] == 0


# --------------------------------------------------------------------------- security
@pytest.mark.parametrize("who", ["trainer", "employee", "student", None])
def test_only_admins_can_import(client, who):
    h = login(client, who) if who else {}
    expect = 401 if who is None else 403
    assert client.get("/api/employee-import/fields", headers=h).status_code == expect
    assert client.post("/api/employee-import/parse", headers=h, files={"file": ("a.csv", b"x")}).status_code == expect
    assert client.post("/api/employee-import/commit", headers=h, json={"records": [{"row": 2}]}).status_code == expect
    assert client.get("/api/employee-import/exports/qr.zip", headers=h).status_code == expect
    assert client.get("/api/employee-import/template.csv", headers=h).status_code == expect


def test_no_ai_provider_is_called_during_import(client, admin, monkeypatch):
    from app.services import ai

    def forbidden(*a, **k):
        raise AssertionError("employee data must never reach an AI provider")
    monkeypatch.setattr(ai, "_call_provider", forbidden)
    monkeypatch.setattr(ai, "generate_structured", forbidden)
    run(client, admin, csv_bytes(people(2)))


# --------------------------------------------------------------------------- Google Sheets (mocked Google API)
@pytest.fixture
def google(monkeypatch, tmp_path):
    from app.config import get_settings
    key = tmp_path / "sa.json"
    key.write_text(json.dumps({"type": "service_account", "client_email": "importer@proj.iam.gserviceaccount.com",
                               "private_key": "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----\n"}))
    monkeypatch.setattr(get_settings(), "google_service_account_file", str(key))
    monkeypatch.setattr(gs, "_access_token", lambda: "ya29.test-token")
    sheet = {"shared": True, "values": []}
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        assert req.headers["Authorization"] == "Bearer ya29.test-token"
        if sheet.get("error"):
            return sheet["error"]
        if not sheet["shared"]:
            return httpx.Response(403, json={"error": {"code": 403}})
        if "/values/" in req.url.path:
            return httpx.Response(200, json={"values": sheet["values"]})
        return httpx.Response(200, json={"properties": {"title": "Onboarding"},
                                         "sheets": [{"properties": {"title": "Form Responses 1", "sheetId": 1}}]})
    real = httpx.Client
    monkeypatch.setattr(gs.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return sheet, seen


URL = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=0"


def test_google_sheets_import_uses_same_preview(client, admin, google):
    sheet, seen = google
    tag = f"g{next(_seq)}"
    sheet["values"] = [["Timestamp", "Full name", "Email address", "Phone number", "Designation", "Department",
                        "Branch", "Joining date"],
                       ["12/08/2026 10:00:00", f"Form {tag}", f"{tag}@corp.example", "+91 90000 11111", "Designer",
                        "Product", "Chennai", "08/12/2026"]]
    st = client.get("/api/employee-import/google/status", headers=admin).json()
    assert st["configured"] and st["service_account_email"] == "importer@proj.iam.gserviceaccount.com"
    assert st["hint"] is None and "PRIVATE KEY" not in json.dumps(st)
    ws = client.post("/api/employee-import/google/worksheets", headers=admin, json={"url": URL}).json()
    assert ws["sheets"][0]["title"] == "Form Responses 1"
    p = client.post("/api/employee-import/google/fetch", headers=admin, json={"url": URL, "sheet": "Form Responses 1"})
    assert p.status_code == 200, p.text
    p = p.json()
    assert p["source"] == "google_sheets" and p["mapping"]["full_name"] == "Full name"
    recs = records(p)
    v = client.post("/api/employee-import/validate", headers=admin, json={"records": recs}).json()
    assert v["rows"][0]["status"] == "new" and v["rows"][0]["values"]["joining_date"] == "2026-12-08"
    c = client.post("/api/employee-import/commit", headers=admin,
                    json={"records": recs, "source": "google_sheets", "filename": p["filename"]}).json()
    assert c["batch"]["created"] == 1 and c["batch"]["source"] == "google_sheets"
    assert all(r.url.host in ("sheets.googleapis.com",) for r in seen)


def test_google_sheet_not_shared_gives_clear_instruction(client, admin, google):
    sheet, _ = google
    sheet["shared"] = False
    r = client.post("/api/employee-import/google/worksheets", headers=admin, json={"url": URL})
    assert r.status_code == 403 and "importer@proj.iam.gserviceaccount.com" in r.json()["detail"]
    assert "does not need to be public" in r.json()["detail"]


def test_google_not_configured_falls_back_to_files(client, admin):
    st = client.get("/api/employee-import/google/status", headers=admin).json()
    assert st["configured"] is False and "GOOGLE_SERVICE_ACCOUNT_FILE" in st["hint"]
    r = client.post("/api/employee-import/google/fetch", headers=admin, json={"url": URL})
    assert r.status_code == 503 and "CSV and Excel upload still work" in r.json()["detail"]


def test_google_key_permissions_and_default_location(monkeypatch, tmp_path):
    from app.config import get_settings
    key = tmp_path / "service-account.json"
    key.write_text(json.dumps({"type": "service_account", "client_email": "x@p.iam.gserviceaccount.com",
                               "project_id": "p", "private_key": "-----BEGIN PRIVATE KEY-----\nx\n"}))
    key.chmod(0o644)
    monkeypatch.setattr(get_settings(), "google_service_account_file", None)      # unset -> default location
    monkeypatch.setattr(gs, "DEFAULT_KEY", key)
    st = gs.status()
    assert st["configured"] and st["project_id"] == "p" and any("chmod 600" in w for w in st["warnings"])
    key.chmod(0o600)
    assert gs.status()["warnings"] == []
    monkeypatch.setattr(get_settings(), "google_service_account_file", "")        # explicitly disabled
    assert not gs.status()["configured"]


def test_google_api_not_enabled_says_how_to_fix(client, admin, google):
    sheet, _ = google
    sheet["error"] = httpx.Response(403, json={"error": {"code": 403, "status": "PERMISSION_DENIED", "message":
                                    "Google Sheets API has not been used in project 123 before or it is disabled.",
                                    "details": [{"reason": "SERVICE_DISABLED"}]}})
    r = client.post("/api/employee-import/google/worksheets", headers=admin, json={"url": URL})
    assert r.status_code == 403 and "sheets.googleapis.com" in r.json()["detail"] and "not enabled" in r.json()["detail"]


def test_google_connection_test_endpoint(client, admin, google):
    sheet, _ = google
    sheet["values"] = [["Timestamp", "Full name", "Email address"], ["1/1/2026", "Asha Rao", "asha@example.com"]]
    r = client.post("/api/employee-import/google/test", headers=admin, json={"url": URL}).json()
    assert r["ok"] and r["token"] and r["sheet"]["data_rows"] == 1 and r["sheet"]["header"][1] == "Full name"
    sheet["shared"] = False
    r = client.post("/api/employee-import/google/test", headers=admin, json={"url": URL})
    assert r.status_code == 403 and "importer@proj.iam.gserviceaccount.com" in r.json()["detail"]
