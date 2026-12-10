"""Profile photos (onboarding + update requests), privacy, branch dropdown and ID-card improvements."""
import io
import json
import zipfile
from itertools import count

import openpyxl
import pytest
from PIL import Image
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import CompanyInfo, Employee, FormSubmission, OfficeLocation, PhotoRequest, StudentProfile, User
from app.services import collect as col
from app.services import photos
from app.services.id_cards import card_image, card_site

from .conftest import login
from .test_collect import emp_values, make_form, stu_values, subs, tag, token_of

_n = count(1)


@pytest.fixture(autouse=True)
def _fresh_throttle():
    col.submit_throttle.reset()
    yield


def img(fmt="JPEG", size=(400, 300), color=(200, 30, 30), mode="RGB", exif=None) -> bytes:
    im = Image.new(mode, size, color)
    buf = io.BytesIO()
    kw = {"exif": exif} if exif is not None else {}
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


def gps_exif(orientation=None):
    ex = Image.Exif()
    ex[0x010F] = "SecretCam"                       # Make
    ex[0x8825] = {1: "N", 2: (17.0, 26.0, 0.0)}   # GPSInfo
    if orientation:
        ex[0x0112] = orientation
    return ex


def submit_mp(client, form, values, photo=None, photo_public=True, name="me.jpg", ctype="image/jpeg"):
    files = {"photo": (name, photo, ctype)} if photo is not None else None
    data = {"payload": json.dumps({"values": values, "photo_public": photo_public})}
    return client.post(f"/api/public/forms/{token_of(form)}/submit", data=data, files=files or {"x": ("", b"")})


# --------------------------------------------------------------------------- image validation
def test_clean_validates_real_content_and_strips_metadata():
    out = photos.clean(img(exif=gps_exif()))
    im = Image.open(io.BytesIO(out))
    assert im.format == "JPEG" and im.size == (photos.SIZE, photos.SIZE)
    assert not im.getexif() and "icc_profile" not in im.info and b"SecretCam" not in out
    # EXIF orientation is applied before the metadata is dropped (a tall photo stays tall-then-cropped, upright).
    rot = photos.clean(img(size=(400, 200), exif=gps_exif(orientation=6)))
    assert not Image.open(io.BytesIO(rot)).getexif()
    for fmt in ("PNG", "WEBP"):
        assert Image.open(io.BytesIO(photos.clean(img(fmt)))).format == "JPEG"
    transparent = photos.clean(img("PNG", mode="RGBA", color=(0, 0, 0, 0)))
    assert Image.open(io.BytesIO(transparent)).getpixel((5, 5))[0] > 240         # white, not black
    bad = [b"not an image at all", b"\xff\xd8\xff\xe0" + b"\x00" * 200, img("GIF"), img("BMP"),
           img(size=(40, 40)), img()[:400]]
    for raw in bad:
        with pytest.raises(Exception) as exc:
            photos.clean(raw)
        assert getattr(exc.value, "status_code", None) == 422, raw[:20]
    with pytest.raises(Exception) as exc:
        photos.clean(b"\xff\xd8" + b"0" * (photos.MAX_BYTES + 1))
    assert exc.value.status_code == 413
    bomb = io.BytesIO()
    Image.new("1", (7000, 7000)).save(bomb, format="PNG")                        # 49 MP, a few KB on disk
    with pytest.raises(Exception) as exc:
        photos.clean(bomb.getvalue())
    assert exc.value.status_code == 422 and "pixels" in str(exc.value.detail)


# --------------------------------------------------------------------------- onboarding photo flow
def test_photo_private_until_approval_then_on_profile_and_card(client, admin, employee):
    f = make_form(client, admin, field_config={"photo": "required"})
    t = tag()
    r = submit_mp(client, f, emp_values(t))
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "photo"
    r = submit_mp(client, f, emp_values(t), img("PNG", color=(10, 160, 60)), name="x.png", ctype="image/png")
    assert r.status_code == 201, r.text
    s = subs(client, admin, f)[0]
    assert s["has_photo"] and "photo_path" not in s
    with SessionLocal() as db:
        rel = db.get(FormSubmission, s["id"]).photo_path
    priv = get_settings().private_upload_path / rel
    assert priv.is_file() and get_settings().upload_path.resolve() not in priv.resolve().parents
    assert client.get(f"/uploads/{rel}").status_code == 404                       # not publicly served
    assert client.get(f"/api/collect/submissions/{s['id']}/photo", headers=employee).status_code == 403
    assert client.get(f"/api/collect/submissions/{s['id']}/photo").status_code == 401
    ph = client.get(f"/api/collect/submissions/{s['id']}/photo", headers=admin)
    assert ph.status_code == 200 and ph.headers["content-type"] == "image/jpeg" and "no-store" in ph.headers["cache-control"]

    out = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    res = out["results"][0]
    assert res["status"] == "approved"
    assert not priv.exists()                                                      # private copy removed
    with SessionLocal() as db:
        e = db.scalar(select(Employee).where(Employee.employee_code == res["code"]))
        assert e.photo_path and (get_settings().upload_path / e.photo_path).is_file() and e.show_photo_public
        token = e.qr_token
    pub = client.get(f"/api/public/employees/{token}").json()["employee"]
    assert pub["photo_url"] and client.get(pub["photo_url"]).status_code == 200
    cards = client.get(f"/api/collect/forms/{f['id']}/exports/id-cards.zip", headers=admin)
    z = zipfile.ZipFile(io.BytesIO(cards.content))
    png = Image.open(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith(".png"))))).convert("RGB")
    px = png.getpixel((319, 140 + 98))                                            # centre of the photo circle
    assert px[1] > 120 and px[0] < 80, px                                         # green photo, not brand initials


def test_photo_privacy_choice_and_admin_toggle(client, admin):
    f = make_form(client, admin, "student")
    t = tag()
    assert submit_mp(client, f, stu_values(t), img(), photo_public=False).status_code == 201
    s = subs(client, admin, f)[0]
    assert s["photo_public"] is False
    res = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()["results"][0]
    with SessionLocal() as db:
        p = db.scalar(select(StudentProfile).where(StudentProfile.student_code == res["code"]))
        token, has = p.qr_token, bool(p.photo_path)
    assert has
    assert client.get(f"/api/public/students/{token}").json()["student"]["photo_url"] is None
    client.post(f"/api/collect/submissions/{s['id']}/photo-visibility", json={"public": True}, headers=admin)
    assert client.get(f"/api/public/students/{token}").json()["student"]["photo_url"]
    # The ID card always carries the photo.
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/collect/forms/{f['id']}/exports/id-cards.zip", headers=admin).content))
    card = Image.open(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith(".png"))))).convert("RGB")
    assert card.getpixel((319, 238))[0] > 150                                    # red photo


def test_admin_replaces_and_removes_photo_before_approval(client, admin):
    f = make_form(client, admin, field_config={"photo": "required"})
    t = tag()
    submit_mp(client, f, emp_values(t), img())
    s = subs(client, admin, f)[0]
    with SessionLocal() as db:
        first = db.get(FormSubmission, s["id"]).photo_path
    r = client.post(f"/api/collect/submissions/{s['id']}/photo", headers=admin,
                    files={"file": ("n.webp", img("WEBP", color=(0, 0, 255)), "image/webp")})
    assert r.status_code == 200 and r.json()["has_photo"]
    assert not (get_settings().private_upload_path / first).exists()
    bad = client.post(f"/api/collect/submissions/{s['id']}/photo", headers=admin,
                      files={"file": ("evil.jpg", b"<?php echo 1; ?>", "image/jpeg")})
    assert bad.status_code == 422
    r = client.delete(f"/api/collect/submissions/{s['id']}/photo", headers=admin).json()
    assert not r["has_photo"] and any(e["field"] == "photo" for e in r["errors"])  # required -> must be fixed
    blocked = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    assert blocked["results"][0]["status"] == "blocked"
    client.post(f"/api/collect/submissions/{s['id']}/photo", headers=admin, files={"file": ("a.jpg", img(), "image/jpeg")})
    ok = client.post(f"/api/collect/forms/{f['id']}/approve", json={"ids": [s["id"]]}, headers=admin).json()
    assert ok["results"][0]["status"] == "approved"
    assert client.post(f"/api/collect/submissions/{s['id']}/photo", headers=admin,
                       files={"file": ("a.jpg", img(), "image/jpeg")}).status_code == 409


def test_hidden_photo_is_ignored_and_form_delete_removes_photos(client, admin):
    f = make_form(client, admin, field_config={"photo": "hidden"})
    assert "photo" not in [x["key"] for x in client.get(f"/api/public/forms/{token_of(f)}").json()["fields"]]
    assert submit_mp(client, f, emp_values(tag()), img()).status_code == 201
    assert subs(client, admin, f)[0]["has_photo"] is False
    g = make_form(client, admin)
    submit_mp(client, g, emp_values(tag()), img())
    with SessionLocal() as db:
        rel = db.scalars(select(FormSubmission.photo_path).where(FormSubmission.form_id == g["id"])).first()
    assert (get_settings().private_upload_path / rel).is_file()
    client.delete(f"/api/collect/forms/{g['id']}", headers=admin)
    assert not (get_settings().private_upload_path / rel).exists()


# --------------------------------------------------------------------------- branch
def test_branch_hidden_by_default_and_dropdown_from_office_locations(client, admin):
    f = make_form(client, admin)
    assert f["field_config"]["branch"] == "hidden"
    with SessionLocal() as db:
        cities = [b["city"] for b in db.get(CompanyInfo, 1).branches]
        db.add(OfficeLocation(name=f"Campus {tag()}", latitude=17.4, longitude=78.4, radius_m=150))
        db.commit()
        offices = [o.name for o in db.scalars(select(OfficeLocation).where(OfficeLocation.is_active.is_(True)))]
    g = make_form(client, admin, field_config={"branch": "required"})
    branch = next(x for x in client.get(f"/api/public/forms/{token_of(g)}").json()["fields"] if x["key"] == "branch")
    assert branch["type"] == "select" and set(cities + offices) <= set(branch["options"])
    assert client.get("/api/collect/fields", headers=admin).json()["branches"] == branch["options"]
    t = tag()
    bad = submit_mp(client, g, emp_values(t, branch="Narnia"))
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "branch"
    assert submit_mp(client, g, emp_values(t, branch=cities[0].upper())).status_code == 201
    assert subs(client, admin, g)[0]["values"]["branch"] == cities[0]            # canonical spelling
    # Files keep their existing branch text (compatible with the importer).
    data = (f"Full Name,Email Address,Designation,Department,Branch,Date of Joining\n"
            f"Old Branch {t},ob.{t}@corp.example,Dev,Eng,Pune Old Office,05/01/2026\n")
    client.post(f"/api/collect/forms/{g['id']}/upload", headers=admin, files={"file": ("e.csv", data.encode(), "text/csv")})
    fb = next(s for s in subs(client, admin, g) if s["source"] == "file")
    assert fb["values"]["branch"] == "Pune Old Office" and not fb["errors"]
    assert fb["values"]["joining_date"] == "2026-01-05"                          # DD/MM/YYYY read correctly


# --------------------------------------------------------------------------- update requests
def test_employee_photo_update_request_keeps_qr(client, admin, student):
    emp = login(client, "employee")
    with SessionLocal() as db:
        e = db.scalar(select(Employee).join(User, Employee.user_id == User.id).where(User.username == "employee"))
        before = (e.id, e.employee_code, e.qr_token, e.photo_path)
    r = client.post("/api/employees/me/photo-request", headers=emp, files={"file": ("me.jpg", img(color=(5, 5, 200)), "image/jpeg")})
    assert r.status_code == 201 and r.json()["request"]["status"] == "pending"
    r2 = client.post("/api/employees/me/photo-request", headers=emp, files={"file": ("me2.jpg", img(color=(5, 200, 5)), "image/jpeg")})
    assert r2.json()["request"]["status"] == "pending"
    assert client.get("/api/employees/me/photo-request/photo", headers=emp).status_code == 200
    pending = client.get("/api/collect/photo-requests", headers=admin).json()
    mine = [x for x in pending if x["employee_id"] == before[0]]
    assert len(mine) == 1                                                          # the older one was replaced
    assert client.get("/api/collect/photo-requests", headers=emp).status_code == 403
    assert client.post("/api/employees/me/photo-request", headers=student,
                       files={"file": ("s.jpg", img(), "image/jpeg")}).status_code == 404
    assert client.post("/api/employees/me/photo-request", headers=emp,
                       files={"file": ("x.jpg", b"GIF89a....", "image/jpeg")}).status_code == 422
    ok = client.post(f"/api/collect/photo-requests/{mine[0]['id']}/approve", headers=admin)
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    with SessionLocal() as db:
        e = db.get(Employee, before[0])
        assert (e.employee_code, e.qr_token) == before[1:3] and e.photo_path != before[3]
        assert Image.open(get_settings().upload_path / e.photo_path).getpixel((300, 300))[1] > 150
        assert all(r.photo_path is None for r in db.scalars(select(PhotoRequest).where(PhotoRequest.employee_id == e.id)))
    client.post("/api/employees/me/photo-request", headers=emp, files={"file": ("me.jpg", img(), "image/jpeg")})
    rid = client.get("/api/collect/photo-requests", headers=admin).json()[0]["id"]
    rej = client.post(f"/api/collect/photo-requests/{rid}/reject", json={"note": "Blurry"}, headers=admin).json()
    assert rej["status"] == "rejected"
    mine = client.get("/api/employees/me/photo-request", headers=emp).json()
    assert mine["request"]["status"] == "rejected" and mine["request"]["note"] == "Blurry"


def test_public_employee_photo_respects_privacy(client, admin):
    with SessionLocal() as db:
        e = db.scalar(select(Employee).where(Employee.photo_path.is_not(None), Employee.is_active.is_(True)))
        if e is None:
            e = db.scalar(select(Employee).where(Employee.is_active.is_(True)))
        eid, token = e.id, e.qr_token
    client.post(f"/api/employees/{eid}/photo", headers=admin, files={"file": ("p.jpg", img(), "image/jpeg")})
    assert client.get(f"/api/public/employees/{token}").json()["employee"]["photo_url"]
    r = client.patch(f"/api/employees/{eid}", json={"show_photo_public": False}, headers=admin)
    assert r.status_code == 200 and r.json()["show_photo_public"] is False
    assert client.get(f"/api/public/employees/{token}").json()["employee"]["photo_url"] is None
    client.patch(f"/api/employees/{eid}", json={"show_photo_public": True}, headers=admin)
    # Admin upload is also cleaned: square, no metadata.
    with SessionLocal() as db:
        im = Image.open(get_settings().upload_path / db.get(Employee, eid).photo_path)
        assert im.size == (photos.SIZE, photos.SIZE) and not im.getexif()


# --------------------------------------------------------------------------- ID card & directory
def test_card_website_placeholder_hidden_and_directory_photo_column(client, admin):
    assert card_site("https://www.example.com") == "" and card_site("") == "" and card_site(None) == ""
    assert card_site("https://www.acme-corp.in/") == "www.acme-corp.in"
    e = Employee(employee_code="EMP-9999", full_name="Card Test", designation="Dev", department="Eng",
                 qr_token="tok", photo_path=None)
    with_site = card_image(e, "Acme", "https://x.test/e/tok", "www.acme-corp.in")
    without = card_image(e, "Acme", "https://x.test/e/tok", "")
    region = (380, 1012 - 120 + 45, 598, 1012 - 120 + 80)                       # where the website line is drawn
    assert with_site.crop(region).getextrema() != without.crop(region).getextrema()
    x = client.get("/api/employee-import/exports/directory.xlsx", headers=admin)
    head = [c.value for c in next(openpyxl.load_workbook(io.BytesIO(x.content)).active.iter_rows())]
    assert head[-1] == "Photo"
