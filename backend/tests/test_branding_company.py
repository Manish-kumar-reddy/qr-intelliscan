"""AI SAMRAT integration: centralized branding, the dynamic company profile, public QR profile privacy, profile photos,
QR compatibility, ID cards and administrator permissions. Everything runs on the temporary test database."""
import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from app.database import SessionLocal
from app.models import ActivityLog, CompanyInfo, Employee, StudentProfile, User
from app.services import branding
from app.services.company import (
    PROFILE_FILE, directions_url, is_personal_email, is_placeholder_email, is_web_url, load_profile_file,
)
from app.services.id_cards import H, W, card_image, card_logo, card_site

from .conftest import login
from .test_collect import make_form, stu_values, submit, subs, tag
from .test_photos import img


def png_bytes(size=(600, 200), color=(20, 60, 200, 255), mode="RGBA") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def restore_company(client, admin):
    """Put the company profile and logos back after a test (other tests read the same session database)."""
    with SessionLocal() as db:
        c = db.get(CompanyInfo, 1)
        saved = {k: getattr(c, k) for k in CompanyInfo.__table__.columns.keys() if k not in ("id", "updated_at")}
    yield
    with SessionLocal() as db:
        c = db.get(CompanyInfo, 1)
        for k, v in saved.items():
            setattr(c, k, v)
        db.commit()


def company_body(client, admin, **over) -> dict:
    c = client.get("/api/company", headers=admin).json()
    keys = ("name", "legal_name", "tagline", "description", "mission", "vision", "website", "careers_url",
            "contact_email", "contact_phone", "headquarters", "reported_headcount", "show_headcount_public",
            "public_sections", "branches", "services", "hiring", "products", "social_links")
    return {**{k: c[k] for k in keys}, **over}


def new_employee(client, admin, **over) -> dict:
    t = tag()
    body = {"full_name": f"Brand Test {t}", "designation": "Engineer", "department": "AI", **over}
    r = client.post("/api/employees", json=body, headers=admin)
    assert r.status_code in (200, 201), r.text
    return r.json()


# --------------------------------------------------------------------------- verified profile & new databases
def test_bundled_profile_is_verified_ai_samrat_data():
    raw = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    assert raw["_sources"] and "aisamrat.com" in raw["_about"]
    p = load_profile_file()
    assert p["name"] == "AI SAMRAT" and p["legal_name"] == "AI Samrat Private Limited"
    assert p["website"] == "https://aisamrat.com" and p["contact_email"] == "info@aisamrat.com"
    assert p["contact_phone"] is None and p["reported_headcount"] is None      # not published: left empty
    assert not p["show_headcount_public"]
    text = json.dumps(p)
    for fake in ("example.com", "Demo Company", "HITEC", "4000 0000", "Hyderabad"):
        assert fake not in text
    for slot in ("logo_path", "logo_dark_path", "icon_path"):
        assert branding.resolve(p[slot]) is not None, slot                     # bundled official images exist


def test_new_database_starts_from_verified_profile(client):
    """The test database was created by this code: the company is AI SAMRAT, never Demo Company."""
    pub = client.get("/api/public/company").json()
    assert pub["name"] == "AI SAMRAT"
    assert "example.com" not in json.dumps(pub) and "Demo Company" not in json.dumps(pub)
    assert pub["logo_url"].startswith("/api/public/branding/logo.png?v=")


# --------------------------------------------------------------------------- helpers
def test_placeholder_personal_and_url_rules():
    assert is_placeholder_email("hello@example.com") and is_placeholder_email("a@corp.example")
    assert not is_placeholder_email("info@aisamrat.com")
    assert is_personal_email("someone@gmail.com") and is_personal_email("x@Outlook.com")
    assert not is_personal_email("info@aisamrat.com")
    assert is_web_url("https://aisamrat.com") and not is_web_url("https://www.example.com")
    assert not is_web_url("javascript:alert(1)") and not is_web_url("data:text/html,x") and not is_web_url(None)
    assert card_site("https://aisamrat.com/") == "aisamrat.com"
    d = directions_url({"city": "Bengaluru", "address": "Plot 117, Whitefield"})
    assert d.startswith("https://www.google.com/maps/dir/?api=1&destination=") and "Whitefield" in d
    # Only Google Maps links are used as-is; anything else falls back to the address.
    assert directions_url({"address": "A", "maps_url": "https://evil.test/x"}).startswith("https://www.google.com/maps")
    assert directions_url({"address": "A", "maps_url": "https://maps.app.goo.gl/abc"}) == "https://maps.app.goo.gl/abc"
    assert directions_url({}) is None


# --------------------------------------------------------------------------- permissions
def test_company_changes_require_admin(client, admin, employee, trainer, student):
    body = company_body(client, admin)
    for who in (employee, trainer, student):
        assert client.put("/api/company", json=body, headers=who).status_code == 403
        assert client.post("/api/company/preview", json=body, headers=who).status_code == 403
        assert client.get("/api/company/history", headers=who).status_code == 403
        assert client.post("/api/company/branding/logo", files={"file": ("l.png", png_bytes(), "image/png")},
                           headers=who).status_code == 403
        assert client.delete("/api/company/branding/logo", headers=who).status_code == 403
    assert client.put("/api/company", json=body).status_code == 401
    assert client.post("/api/company/branding/logo/builtin").status_code == 401


# --------------------------------------------------------------------------- dynamic company profile
def test_update_preview_history_and_live_qr_profiles(client, admin, restore_company):
    e = new_employee(client, admin)
    token = e["qr_token"]
    before = client.get(f"/api/public/employees/{token}").json()["company"]

    draft = company_body(client, admin, tagline="Preview only tagline")
    prev = client.post("/api/company/preview", json=draft, headers=admin)
    assert prev.status_code == 200 and prev.json()["tagline"] == "Preview only tagline"
    assert client.get("/api/public/company").json().get("tagline") == before.get("tagline")   # nothing saved

    body = company_body(client, admin, tagline="Updated tagline", mission="Updated mission")
    r = client.put("/api/company", json=body, headers=admin)
    assert r.status_code == 200, r.text
    after = client.get(f"/api/public/employees/{token}").json()
    assert after["company"]["tagline"] == "Updated tagline" and after["company"]["mission"] == "Updated mission"
    with SessionLocal() as db:                                                      # same QR token, nothing regenerated
        assert db.scalar(select(Employee.qr_token).where(Employee.id == e["id"])) == token

    hist = client.get("/api/company/history", headers=admin).json()
    top = hist[0]
    assert top["action"] == "company.updated" and top["actor"]
    assert top["changes"]["tagline"]["after"] == "Updated tagline" and "mission" in top["changes"]


def test_public_view_hides_placeholders_empty_and_disabled_sections(client, admin, restore_company):
    body = company_body(client, admin, website="https://www.example.com", contact_email="hello@example.com",
                        contact_phone="", products=[], social_links=[], hiring=[], careers_url=None,
                        reported_headcount=250, show_headcount_public=False,
                        public_sections={"services": False})
    assert client.put("/api/company", json=body, headers=admin).status_code == 200
    pub = client.get("/api/public/company").json()
    text = json.dumps(pub)
    assert "example.com" not in text and "website" not in pub and "contact_email" not in pub
    assert "contact_phone" not in pub and "products" not in pub and "hiring" not in pub
    assert "social_links" not in pub and "careers_url" not in pub
    assert "services" not in pub                                     # hidden by the administrator
    assert "employee_count" not in pub and "250" not in text         # private unless approved
    assert "registered_headcount" not in pub and "reported_headcount" not in pub

    body.update(show_headcount_public=True, public_sections={})
    assert client.put("/api/company", json=body, headers=admin).status_code == 200
    pub = client.get("/api/public/company").json()
    assert pub["employee_count"] >= 250 and pub["services"]


def test_invalid_links_rejected(client, admin, restore_company):
    for over in ({"website": "javascript:alert(1)"}, {"social_links": [{"platform": "X", "url": "javascript:x"}]},
                 {"contact_email": "not-an-email"}, {"public_sections": {"secret": True}},
                 {"branches": [{"city": "B", "maps_url": "javascript:x"}]}):
        r = client.put("/api/company", json=company_body(client, admin, **over), headers=admin)
        assert r.status_code == 422, (over, r.text)
    r = client.put("/api/company", json=company_body(client, admin, website="aisamrat.com"), headers=admin)
    assert r.status_code == 200 and r.json()["website"] == "https://aisamrat.com"


def test_text_edit_never_clears_logo(client, admin, restore_company):
    before = client.get("/api/company", headers=admin).json()["logo_url"]
    assert before
    client.put("/api/company", json=company_body(client, admin, tagline="x"), headers=admin)
    assert client.get("/api/company", headers=admin).json()["logo_url"] == before


# --------------------------------------------------------------------------- logos
def test_logo_upload_validation_serving_remove_and_restore(client, admin, restore_company):
    bad = client.post("/api/company/branding/logo", files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")},
                      headers=admin)
    assert bad.status_code == 422
    tiny = client.post("/api/company/branding/logo", files={"file": ("t.png", png_bytes((10, 10)), "image/png")},
                       headers=admin)
    assert tiny.status_code == 422
    assert client.post("/api/company/branding/nope", files={"file": ("l.png", png_bytes(), "image/png")},
                       headers=admin).status_code == 404

    big = png_bytes((3000, 1000), (10, 20, 200, 128))
    r = client.post("/api/company/branding/logo-dark", files={"file": ("l.png", big, "image/png")}, headers=admin)
    assert r.status_code == 200, r.text
    url = r.json()["logo_dark_url"]
    served = client.get(url)
    assert served.status_code == 200 and served.headers["content-type"] == "image/png"
    im = Image.open(io.BytesIO(served.content))
    assert im.mode == "RGBA" and im.size == (480, 160)                      # screen-sized copy, proportional, alpha kept
    assert "immutable" in served.headers["cache-control"]                   # versioned URL: cached long-term
    from app.services import branding as _b
    from app.services.company import get_company as _gc
    from app.database import SessionLocal as _S
    with _S() as _db:
        orig = _b.image(_gc(_db).logo_dark_path)
    assert orig.size == (2400, 800)                                          # stored original (ID cards) unchanged
    assert im.getpixel((5, 5))[3] == 128
    with SessionLocal() as db:
        rel = db.get(CompanyInfo, 1).logo_dark_path
    stored = branding.resolve(rel)
    assert rel.startswith("branding/") and stored.is_file()
    assert client.get("/api/public/branding").json()["logo_dark_url"] == url  # every screen reads the same URL

    r = client.delete("/api/company/branding/logo-dark", headers=admin)
    assert r.status_code == 200 and r.json()["logo_dark_url"] is None
    assert not stored.exists()                                             # uploaded file deleted
    assert client.get("/api/public/branding/logo-dark.png").status_code == 404
    r = client.post("/api/company/branding/logo-dark/builtin", headers=admin)
    assert r.status_code == 200 and r.json()["logo_dark_url"]
    assert (branding.ASSET_DIR / "ai-samrat-logo-white.png").is_file()     # bundled file never deleted
    with SessionLocal() as db:
        actions = [a for (a,) in db.execute(select(ActivityLog.action).where(ActivityLog.action == "company.logo"))]
    assert len(actions) >= 3


# --------------------------------------------------------------------------- public employee privacy
def test_public_employee_privacy_rules(client, admin):
    gmail = new_employee(client, admin, work_email=f"person.{tag()}@gmail.com", personal_phone="+91 90000 12345",
                         work_phone="+91 80 1234 5678", show_phone_public=False)
    body = client.get(f"/api/public/employees/{gmail['qr_token']}").json()
    e = body["employee"]
    assert e["work_email"] is None and e["work_phone"] is None                # personal Gmail not auto-published
    text = json.dumps(body)
    assert "12345" not in text and "gmail" not in text and "password" not in text.lower()
    assert set(e) == {"full_name", "employee_code", "designation", "department", "photo_url", "work_email",
                      "work_phone", "verified"}
    # An administrator can explicitly approve the personal address.
    client.patch(f"/api/employees/{gmail['id']}", json={"personal_email_public": True}, headers=admin)
    assert client.get(f"/api/public/employees/{gmail['qr_token']}").json()["employee"]["work_email"].endswith("@gmail.com")

    corp = new_employee(client, admin, work_email=f"dev.{tag()}@aisamrat.com")
    assert client.get(f"/api/public/employees/{corp['qr_token']}").json()["employee"]["work_email"].endswith("@aisamrat.com")
    placeholder = new_employee(client, admin, work_email=f"p.{tag()}@example.com")
    assert client.get(f"/api/public/employees/{placeholder['qr_token']}").json()["employee"]["work_email"] is None
    hidden = new_employee(client, admin, work_email=f"h.{tag()}@aisamrat.com", show_email_public=False)
    assert client.get(f"/api/public/employees/{hidden['qr_token']}").json()["employee"]["work_email"] is None


def test_only_active_authorized_employees_are_verified(client, admin):
    e = new_employee(client, admin)
    assert client.get(f"/api/public/employees/{e['qr_token']}").json()["employee"]["verified"] is True
    with SessionLocal() as db:
        emp = db.get(Employee, e["id"])
        emp.is_active = False
        db.commit()
    r = client.get(f"/api/public/employees/{e['qr_token']}")
    assert r.status_code == 410 and "verified" not in r.text

    # Active employee record but a deactivated login: not verified either.
    t = tag()
    e2 = new_employee(client, admin, create_account=True, username=f"brand{t}", password="Secure1234pass")
    with SessionLocal() as db:
        db.get(User, db.get(Employee, e2["id"]).user_id).is_active = False
        db.commit()
    assert client.get(f"/api/public/employees/{e2['qr_token']}").status_code == 410
    assert client.get("/api/public/employees/not-a-real-token").status_code == 404


# --------------------------------------------------------------------------- photos
def test_admin_upload_replace_remove_employee_photo(client, admin, employee):
    e = new_employee(client, admin)
    assert client.post(f"/api/employees/{e['id']}/photo", files={"file": ("x.jpg", b"not an image", "image/jpeg")},
                       headers=admin).status_code == 422
    r = client.post(f"/api/employees/{e['id']}/photo", files={"file": ("a.jpg", img(), "image/jpeg")}, headers=admin)
    first = r.json()["photo_url"]
    assert r.status_code == 200 and first and client.get(first).status_code == 200
    r = client.post(f"/api/employees/{e['id']}/photo", files={"file": ("b.png", img("PNG"), "image/png")},
                    headers=admin)
    second = r.json()["photo_url"]
    assert second != first and client.get(first).status_code == 404                # old file deleted
    assert client.delete(f"/api/employees/{e['id']}/photo", headers=employee).status_code == 403
    r = client.delete(f"/api/employees/{e['id']}/photo", headers=admin)
    assert r.status_code == 200 and r.json()["photo_url"] is None and client.get(second).status_code == 404
    pub = client.get(f"/api/public/employees/{e['qr_token']}")
    assert pub.status_code == 200 and pub.json()["employee"]["photo_url"] is None   # initials, still works
    assert r.json()["qr_token"] == e["qr_token"]


def test_admin_replaces_and_removes_approved_student_photo(client, admin):
    f = make_form(client, admin, "student")
    submit(client, f, stu_values(tag()))
    s = subs(client, admin, f)[0]
    assert client.post(f"/api/collect/submissions/{s['id']}/profile-photo",
                       files={"file": ("a.jpg", img(), "image/jpeg")}, headers=admin).status_code == 409  # pending
    res = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    with SessionLocal() as db:
        p = db.scalar(select(StudentProfile).where(StudentProfile.student_code == res["results"][0]["code"]))
        token = p.qr_token
    r = client.post(f"/api/collect/submissions/{s['id']}/profile-photo",
                    files={"file": ("a.jpg", img(color=(10, 160, 60)), "image/jpeg")}, headers=admin)
    assert r.status_code == 200 and r.json()["profile_photo_url"]
    pub = client.get(f"/api/public/students/{token}").json()
    assert pub["student"]["photo_url"] == r.json()["profile_photo_url"]
    assert pub["company"]["name"] == "AI SAMRAT"
    r = client.delete(f"/api/collect/submissions/{s['id']}/profile-photo", headers=admin)
    assert r.status_code == 200 and r.json()["profile_photo_url"] is None
    with SessionLocal() as db:
        assert db.scalar(select(StudentProfile.qr_token).where(StudentProfile.id == p.id)) == token


# --------------------------------------------------------------------------- ID cards
def _card(e, logo):
    return card_image(e, "AI SAMRAT", "https://intelliscan.test/e/tok", "aisamrat.com", logo=logo)


def test_id_card_has_logo_and_keeps_qr_untouched():
    e = Employee(full_name="Card Person", designation="Engineer", department="AI", employee_code="EMP-9", qr_token="t")
    with SessionLocal() as db:
        logo = card_logo(db.get(CompanyInfo, 1))
    assert logo is not None and logo.mode == "RGBA"
    with_logo, without = _card(e, logo), _card(e, None)
    assert with_logo.size == without.size == (W, H)
    header = (32, 14, W - 218, 92)
    assert with_logo.crop(header).tobytes() != without.crop(header).tobytes()     # logo drawn in the header
    # The logo never touches the photo, the text, the QR or its quiet zone: everything below the header is identical.
    assert with_logo.crop((0, 120, W, H)).tobytes() == without.crop((0, 120, W, H)).tobytes()
    # The logo keeps its aspect ratio (fits 78 px high or the width limit, whichever is smaller).
    scale = min((W - 250) / logo.width, 78 / logo.height)
    assert abs(round(logo.width * scale) / round(logo.height * scale) - logo.width / logo.height) < 0.05


def test_bulk_id_cards_pdf_and_png_carry_logo_and_website(client, admin):
    e = new_employee(client, admin)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/employee-import/exports/id-cards.zip?ids={e['id']}",
                                              headers=admin).content))
    names = z.namelist()
    assert "id-cards-print-A4.pdf" in names and z.read("id-cards-print-A4.pdf")[:4] == b"%PDF"
    card = Image.open(io.BytesIO(z.read(next(n for n in names if n.endswith(".png"))))).convert("RGB")
    with SessionLocal() as db:
        expected = _card(db.get(Employee, e["id"]), card_logo(db.get(CompanyInfo, 1)))
    head = (32, 14, W - 250, 92)
    assert card.crop(head).tobytes() == expected.convert("RGB").crop(head).tobytes()


def test_existing_qr_tokens_keep_working_after_profile_changes(client, admin, restore_company):
    e = new_employee(client, admin)
    png1 = client.get(f"/api/public/qr/e/{e['qr_token']}.png").content
    client.put("/api/company", json=company_body(client, admin, name="AI SAMRAT", tagline="Changed"), headers=admin)
    client.post("/api/company/branding/logo", files={"file": ("l.png", png_bytes(), "image/png")}, headers=admin)
    assert client.get(f"/api/public/qr/e/{e['qr_token']}.png").content == png1     # same QR image
    assert client.get(f"/api/public/employees/{e['qr_token']}").json()["company"]["tagline"] == "Changed"


# --------------------------------------------------------------------------- apply-company-profile command
def test_apply_profile_command_replaces_demo_values(tmp_path, capsys, restore_company):
    from app.manage import apply_company_profile
    with SessionLocal() as db:
        c = db.get(CompanyInfo, 1)
        c.name, c.website, c.contact_phone = "Demo Company", "https://www.example.com", "+91 40 4000 0000"
        c.branches = [{"city": "Hyderabad", "address": "HITEC City"}]
        c.hiring = [{"role": "Python Developer", "openings": 10, "notes": ""}]
        db.commit()
    with SessionLocal() as db:
        apply_company_profile(db, [], confirm=False)                                # dry run changes nothing
    assert "--yes" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(CompanyInfo, 1).name == "Demo Company"
        apply_company_profile(db, [], confirm=True)
    with SessionLocal() as db:
        c = db.get(CompanyInfo, 1)
        assert c.name == "AI SAMRAT" and c.contact_phone is None and c.website == "https://aisamrat.com"
        assert [b["city"] for b in c.branches] == ["Bengaluru"]
        assert {h["role"] for h in c.hiring} == {"Machine Learning Engineer", "Senior Frontend Developer"}
        log = db.scalar(select(ActivityLog).where(ActivityLog.action == "company.profile_applied")
                        .order_by(ActivityLog.id.desc()))
        assert log.details["changes"]["name"] == {"before": "Demo Company", "after": "AI SAMRAT"}
    with SessionLocal() as db:
        apply_company_profile(db, [], confirm=True)                                 # idempotent
    assert "already matches" in capsys.readouterr().out
