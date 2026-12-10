"""Real Google Sheets / Google Form integration check - run after setting up the service account:

    cd backend && .venv/bin/python -m scripts.sheets_check                       # key + token only
    cd backend && .venv/bin/python -m scripts.sheets_check "<sheet link>"        # + read the sheet, validate rows
    cd backend && .venv/bin/python -m scripts.sheets_check "<sheet link>" --approve
        # + run the full approval on a THROWAWAY COPY of your database: creates the employees, logins, QR codes and
        #   ID cards there and reports the result. Your real database is never written to.

The key itself is never printed. Rows are read with read-only scopes; nothing is written to Google.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
args = [a for a in sys.argv[1:] if not a.startswith("--")]
url = args[0] if args else None
sheet_name = args[1] if len(args) > 1 else None
approve = "--approve" in sys.argv

# Work on a copy of the real database so validation sees real duplicates, but nothing real is changed.
tmp = Path(tempfile.mkdtemp())
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from app.config import get_settings  # noqa: E402

real_db = get_settings().db_url.removeprefix("sqlite:///")
if not Path(real_db).is_file():
    sys.exit(f"Database not found: {real_db}")
if Path(real_db).is_file():
    shutil.copy2(real_db, tmp / "copy.db")
os.environ.update({"DATABASE_URL": f"sqlite:///{tmp / 'copy.db'}", "UPLOAD_DIR": str(tmp / "uploads"),
                   "SEED_DEMO_DATA": "false", "LEGACY_DB_PATH": str(tmp / "none.db")})
get_settings.cache_clear() if hasattr(get_settings, "cache_clear") else None

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import create_access_token  # noqa: E402
from app.services import google_sheets as gs  # noqa: E402


def step(ok: bool, text: str):
    print(f"  {'OK  ' if ok else 'FAIL'}  {text}")
    if not ok:
        sys.exit(1)


print("1. Service-account key")
st = gs.status()
step(st["configured"], f"key file {st.get('key_file')}" if st["configured"] else st["hint"])
print(f"        share sheets with: {st['service_account_email']}  (project {st.get('project_id')})")
for w in st["warnings"]:
    print(f"  WARN  {w}")

print("2. Google sign-in (real token request)")
try:
    gs.test_connection()
    step(True, "Google issued an access token (read-only scopes)")
except gs.SheetsError as e:
    step(False, e.message)

if not url:
    print("\nKey works. Pass a sheet link to test reading it:  python -m scripts.sheets_check \"<link>\"")
    sys.exit(0)

print("3. Read the sheet")
try:
    meta = gs.worksheets(url)
    names = [s["title"] for s in meta["sheets"]]
    sheet = sheet_name if sheet_name in names else names[0]
    rows = gs.values(url, sheet)
    step(True, f"“{meta['title']}” → worksheets {names}; reading “{sheet}”: {max(0, len(rows) - 1)} data rows")
    print(f"        header: {rows[0] if rows else []}")
except gs.SheetsError as e:
    step(False, e.message)

with TestClient(app) as c:
    with SessionLocal() as db:
        admin = db.scalars(select(User).where(User.role == "admin", User.is_active.is_(True))).first()
        if not admin:
            sys.exit("No active admin account in the database copy.")
        h = {"Authorization": f"Bearer {create_access_token(admin)}"}
    print("4. Map columns and validate (same API as the wizard)")
    p = c.post("/api/employee-import/google/fetch", headers=h, json={"url": url, "sheet": sheet})
    step(p.status_code == 200, f"fetch: {p.status_code}" + ("" if p.status_code == 200 else f" {p.json().get('detail')}"))
    p = p.json()
    mapped = {k: v for k, v in p["mapping"].items() if v}
    print(f"        mapping: {mapped}")
    idx = {col: i for i, col in enumerate(p["columns"])}
    recs = [{"row": n + 2, **{k: (r[idx[col]] if col and idx[col] < len(r) else "") for k, col in p["mapping"].items()}}
            for n, r in enumerate(p["rows"])]
    if not recs:
        print("        the sheet has no data rows yet - submit the form once, then run this again")
        sys.exit(0)
    v = c.post("/api/employee-import/validate", headers=h, json={"records": recs}).json()
    s = v["summary"]
    step(True, f"{s['total']} rows: {s['new']} new, {s['existing']} existing, {s['in_file_duplicates']} duplicates "
               f"in the sheet, {s['invalid']} invalid")
    for r in v["rows"]:
        if r["status"] in ("invalid", "duplicate"):
            print(f"        row {r['row']}: {r['status']} - {'; '.join(e['message'] for e in r['errors'])[:160]}")
    if not approve:
        print("\nReading and validation work. Add --approve to run the full approval on a throwaway copy.")
        sys.exit(0)

    print("5. Approve on a THROWAWAY COPY of the database (your real data is not touched)")
    good = [rec for rec, row in zip(recs, v["rows"]) if row["status"] == "new"]
    if not good:
        print("        no new valid rows to approve")
        sys.exit(0)
    r = c.post("/api/employee-import/commit", headers=h,
               json={"records": good, "source": "google_sheets", "filename": p["filename"], "import_photos": False})
    step(r.status_code == 200, f"commit: {r.status_code}" + ("" if r.status_code == 200 else f" {r.text[:200]}"))
    b = r.json()["batch"]
    step(b["created"] == len(good), f"created {b['created']} employees with logins (temporary passwords shown "
                                    "once in the wizard; not printed here)")
    ids = [x["employee_id"] for x in r.json()["results"] if x.get("employee_id")]
    qr = c.get("/api/employee-import/exports/qr.zip", headers=h, params={"batch_id": b["id"]})
    step(qr.status_code == 200 and len(qr.content) > 200, f"QR codes ZIP: {len(qr.content)} bytes")
    cards = c.get("/api/employee-import/exports/id-cards.zip", headers=h, params={"batch_id": b["id"]})
    step(cards.status_code == 200 and len(cards.content) > 1000, f"ID cards ZIP (PNGs + A4 PDF): {len(cards.content)} bytes")
    print(f"\nFull workflow works: Google Sheet → validation → approval → {len(ids) or b['created']} profiles, "
          "logins, QR codes and ID cards (on the copy).")
shutil.rmtree(tmp, ignore_errors=True)
