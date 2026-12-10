"""Bulk employee import & automated onboarding (admin only, deterministic - no AI).

parse (CSV / XLSX / Google Sheet) -> map -> validate (editable preview) -> commit (single transaction) -> exports.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Employee, ImportBatch, User
from ..security import require_admin
from ..services import employee_import as imp
from ..services import google_sheets as gs
from ..services.company import get_company, registered_headcount
from ..services.id_cards import card_logo, card_site, cards_zip, qr_zip
from ..services.uploads import save_image_bytes
from ..services.uploads import upload_url
from ..utils import audit, iso_utc, now_utc, public_base_url, qr_url

router = APIRouter(prefix="/api/employee-import", tags=["Employee import"])
log = logging.getLogger("qr_intelliscan.import")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _file(content: bytes, name: str, media: str) -> Response:
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                        "Cache-Control": "no-store"})


def _bad_file(exc: Exception):
    raise HTTPException(422, {"reason": "bad_file", "message": str(exc)})


def _sheets_error(exc: gs.SheetsError):
    raise HTTPException(exc.status_code, {"reason": "google_sheets", "message": exc.message})


# --------------------------------------------------------------------------- reference data
@router.get("/fields", summary="Import fields, limits and Google Sheets status")
def fields(_: User = Depends(require_admin)):
    return {"fields": [{"key": k, "label": lb, "required": req, "help": hp, "aliases": list(al)}
                       for k, lb, req, al, hp in imp.FIELDS],
            "limits": {"max_rows": imp.MAX_ROWS, "max_bytes": imp.MAX_BYTES,
                       "temp_password_days": imp.TEMP_PASSWORD_DAYS},
            "google": gs.status()}


@router.get("/template.csv", summary="CSV template with sample rows")
def template_csv(_: User = Depends(require_admin)):
    h, rows = imp.template_rows()
    return _file(imp.to_csv(h, rows), "employee-import-template.csv", "text/csv")


@router.get("/template.xlsx", summary="Excel template with sample rows and an Instructions sheet")
def template_xlsx(_: User = Depends(require_admin)):
    h, rows = imp.template_rows()
    content = imp.to_xlsx([("Employees", h, rows), ("Instructions", ["Column", "Required", "Format / rules",
                                                                     "Also recognised as"], imp.instructions_rows())],
                          widths={"Employees": [22, 30, 18, 24, 20, 16, 14, 14, 16, 22],
                                  "Instructions": [18, 12, 70, 50]})
    return _file(content, "employee-import-template.xlsx", XLSX)


# --------------------------------------------------------------------------- sources
@router.post("/parse", summary="Read an uploaded CSV / XLSX file (nothing is saved)")
async def parse(file: UploadFile = File(...), sheet: str | None = Form(None), _: User = Depends(require_admin)):
    raw = await file.read(imp.MAX_BYTES + 1)
    try:
        return imp.parse_upload(file.filename or "", raw, sheet)
    except imp.ImportFileError as exc:
        _bad_file(exc)


class SheetIn(BaseModel):
    url: str = Field(..., min_length=10, max_length=500)
    sheet: str | None = Field(None, max_length=200)


@router.get("/google/status", summary="Google Sheets connection status (no secrets)")
def google_status(_: User = Depends(require_admin)):
    return gs.status()


class SheetTestIn(BaseModel):
    url: str | None = Field(None, max_length=500)


@router.post("/google/test", summary="Test the Google connection for real (token, and optionally read a sheet)")
def google_test(body: SheetTestIn, _: User = Depends(require_admin)):
    try:
        return {"ok": True, **gs.test_connection(body.url or None)}
    except gs.SheetsError as exc:
        _sheets_error(exc)


@router.post("/google/worksheets", summary="List the worksheets of a Google Sheet shared with the service account")
def google_worksheets(body: SheetIn, _: User = Depends(require_admin)):
    try:
        return gs.worksheets(body.url)
    except gs.SheetsError as exc:
        _sheets_error(exc)


@router.post("/google/fetch", summary="Read one worksheet (e.g. Google Form responses) for preview")
def google_fetch(body: SheetIn, _: User = Depends(require_admin)):
    try:
        meta = gs.worksheets(body.url)
        names = [s["title"] for s in meta["sheets"]]
        sheet = body.sheet if body.sheet in names else (names[0] if names else None)
        if not sheet:
            raise gs.SheetsError("The spreadsheet has no worksheets.", 422)
        cols, rows = imp._table(gs.values(body.url, sheet))
    except gs.SheetsError as exc:
        _sheets_error(exc)
    except imp.ImportFileError as exc:
        _bad_file(exc)
    return {"source": "google_sheets", "filename": f"{meta['title']} / {sheet}", "columns": cols, "rows": rows,
            "sheets": names, "sheet": sheet, "mapping": imp.suggest_mapping(cols), "url": body.url}


# --------------------------------------------------------------------------- validate
class Record(BaseModel):
    row: int = Field(..., ge=1, le=100000)
    full_name: str = Field("", max_length=imp.MAX_CELL)
    email: str = Field("", max_length=imp.MAX_CELL)
    phone: str = Field("", max_length=imp.MAX_CELL)
    designation: str = Field("", max_length=imp.MAX_CELL)
    department: str = Field("", max_length=imp.MAX_CELL)
    branch: str = Field("", max_length=imp.MAX_CELL)
    joining_date: str = Field("", max_length=imp.MAX_CELL)
    blood_group: str = Field("", max_length=imp.MAX_CELL)
    employee_id: str = Field("", max_length=imp.MAX_CELL)
    username: str = Field("", max_length=imp.MAX_CELL)
    photo_url: str = Field("", max_length=imp.MAX_CELL)


class ValidateIn(BaseModel):
    records: list[Record] = Field(..., min_length=1, max_length=imp.MAX_ROWS)
    date_order: Literal["DMY", "MDY"] = "DMY"


@router.post("/validate", summary="Validate mapped records against the rules and existing data (nothing is saved)")
def validate(body: ValidateIn, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    return imp.validate_records(db, [r.model_dump() for r in body.records], body.date_order)


# --------------------------------------------------------------------------- commit
class CommitIn(ValidateIn):
    actions: dict[str, Literal["skip", "update", "link", "update_link"]] = Field(default_factory=dict)
    source: Literal["csv", "xlsx", "google_sheets"] = "csv"
    filename: str | None = Field(None, max_length=255)
    create_accounts: bool = True
    import_photos: bool = True


UPDATABLE = (("full_name", "full_name"), ("designation", "designation"), ("department", "department"),
             ("branch", "branch"), ("phone", "work_phone"), ("email", "work_email"), ("joining_date", "joined_on"),
             ("blood_group", "blood_group"))


def _apply_update(e: Employee, v: dict) -> dict:
    """Update approved profile details only. ID, QR token, attendance and login credentials are never touched."""
    diff = {}
    for src, attr in UPDATABLE:
        new = v.get(src)
        if new in (None, ""):
            continue                         # an empty cell never erases existing data
        if attr == "joined_on":
            new = date.fromisoformat(new)
        if getattr(e, attr) != new:
            # The blood group is confidential: record that it changed, never the value.
            diff[attr] = ({"from": "(hidden)", "to": "(hidden)"} if attr == "blood_group"
                          else {"from": str(getattr(e, attr) or ""), "to": str(new)})
            setattr(e, attr, new)
    if e.user and "full_name" in diff:
        e.user.full_name = e.full_name
    return diff


@router.post("/commit", summary="Approve and import: creates employees, logins, QR identities (one transaction)")
def commit(body: CommitIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if not imp.commit_lock.acquire(timeout=120):
        raise HTTPException(409, "Another import is running. Try again in a moment.")
    try:
        return _commit(body, request, admin, db)
    finally:
        imp.commit_lock.release()


def _commit(body: CommitIn, request: Request, admin: User, db: Session) -> dict:
    checked = imp.validate_records(db, [r.model_dump() for r in body.records], body.date_order)["rows"]
    codes = imp.next_codes(db, {r["values"].get("employee_id") for r in checked if r["values"].get("employee_id")})
    from ..services import onboarding_settings as ons
    username_from_id = ons.get(db)["username_from_id"]
    taken = {u.lower() for u in db.scalars(select(User.username))}
    results, rejected, accounts = [], [], []           # accounts: (row_result, employee, values)
    counts = {"created": 0, "updated": 0, "linked": 0, "skipped": 0, "rejected": 0}
    photo_jobs = []
    expires = now_utc() + timedelta(days=imp.TEMP_PASSWORD_DAYS)
    try:
        for r in checked:
            v, row = r["values"], r["row"]
            base = {"row": row, "full_name": v.get("full_name") or r["raw"]["full_name"], "email": v.get("email")}
            if r["status"] in ("invalid", "duplicate"):
                reason = "; ".join(e["message"].rstrip(".") for e in r["errors"]) + "."
                status = "skipped" if r["status"] == "duplicate" else "rejected"
                counts[status] += 1
                results.append({**base, "status": status, "message": reason})
                rejected.append({"row": row, "values": r["raw"], "errors": reason, "status": r["status"]})
                continue
            if r["status"] == "existing":
                e = db.get(Employee, r["match"]["employee_id"])
                action = body.actions.get(str(row), "skip")
                if action not in r["actions"]:
                    action = "skip"
                out = {**base, "employee_id": e.id, "employee_code": e.employee_code, "username": r["match"]["username"]}
                if action == "skip":
                    counts["skipped"] += 1
                    results.append({**out, "status": "skipped", "message": f"Already exists as {e.employee_code}; "
                                                                           "left unchanged."})
                    continue
                msgs, changed = [], False
                if action in ("update", "update_link"):
                    diff = _apply_update(e, v)
                    if diff:
                        counts["updated"] += 1
                        changed = True
                        msgs.append("Updated " + ", ".join(diff))
                if body.import_photos and v.get("photo_url") and not e.photo_path and action != "skip":
                    photo_jobs.append((e, v["photo_url"], out))
                if action in ("link", "update_link") and not e.user_id:
                    out.update({"status": "linked", "message": "; ".join(msgs + ["login created"])})
                    accounts.append((out, e, v))
                    counts["linked"] += 1
                    results.append(out)
                    continue
                if not changed:
                    counts["skipped"] += 1
                    msgs.append("No changes needed" if action != "link" else "Already has a login - unchanged")
                out.update({"status": "updated" if changed else "skipped", "message": "; ".join(msgs)})
                results.append(out)
                continue
            # new employee
            code = v.get("employee_id") or next(codes)
            e = Employee(employee_code=code, full_name=v["full_name"], designation=v["designation"],
                         department=v["department"], branch=v.get("branch"), work_email=v["email"],
                         work_phone=v.get("phone"),
                         joined_on=date.fromisoformat(v["joining_date"]) if v.get("joining_date") else None,
                         blood_group=v.get("blood_group"))
            db.add(e)
            db.flush()
            counts["created"] += 1
            res = {**base, "status": "created", "employee_id": e.id, "employee_code": code, "username": None,
                   "message": "Employee created"}
            results.append(res)
            if body.create_accounts:
                accounts.append((res, e, v))
            if body.import_photos and v.get("photo_url"):
                photo_jobs.append((e, v["photo_url"], res))

        # Logins: usernames, temporary passwords (hashed in parallel), forced change at first sign-in.
        plan = []
        for res, e, v in accounts:
            uname = v.get("username") if v.get("username") and v["username"] not in taken else None
            if uname:
                taken.add(uname)
            elif username_from_id and e.employee_code.lower() not in taken and \
                    imp.USERNAME_OK(e.employee_code.lower()):
                uname = e.employee_code.lower()         # the employee ID is the username (login ignores case)
                taken.add(uname)
            else:
                uname = imp.username_for(e.full_name, taken)
            plan.append((res, e, v, uname, imp.temp_password(uname, v.get("email"))))
        hashes = imp.hash_many([p[4] for p in plan])
        for (res, e, v, uname, pw), h in zip(plan, hashes):
            u = User(username=uname, full_name=e.full_name, email=v.get("email"), role="employee",
                     password_hash=h, is_active=e.is_active, must_change_password=True,
                     temp_password_expires_at=expires)
            db.add(u)
            db.flush()
            e.user_id = u.id
            res["username"] = uname
            res["temp_password"] = pw                    # returned once in this response; never stored or logged
            if res["status"] == "created":
                res["message"] = "Employee and login created"
        db.flush()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        log.exception("Employee import failed; rolled back")
        raise HTTPException(500, "The import failed and was rolled back - nothing was saved. Check the file and "
                                 "try again.")

    # Optional photos from Google Form uploads (best effort; a failure never undoes the import).
    for e, link, res in photo_jobs:
        try:
            e.photo_path = save_image_bytes(gs.drive_file(link), "employees", max_size=600)
        except (gs.SheetsError, HTTPException) as exc:
            msg = exc.message if isinstance(exc, gs.SheetsError) else str(exc.detail)
            res["message"] += f"; photo not imported ({msg[:80]})"

    c = get_company(db)
    headcount = registered_headcount(db)
    if c.reported_headcount is not None and c.reported_headcount < headcount:
        c.reported_headcount = headcount             # keep the published employee count consistent
    batch = ImportBatch(created_by=admin.id, source=body.source, filename=(body.filename or "")[:255] or None,
                        total=len(checked), rejected=counts["rejected"], skipped=counts["skipped"],
                        created=counts["created"], updated=counts["updated"], linked=counts["linked"],
                        results=[{k: v for k, v in r.items() if k != "temp_password"} for r in results],
                        rejected_rows=rejected)
    db.add(batch)
    db.flush()
    audit(db, admin, "employee.bulk_import",
          f"Bulk import #{batch.id} ({body.source}): {counts['created']} created, {counts['updated']} updated, "
          f"{counts['linked']} linked, {counts['skipped']} skipped, {counts['rejected']} rejected",
          entity_type="import_batch", entity_id=batch.id,
          details={"filename": body.filename, **counts}, request=request)
    db.commit()
    return {"batch": batch_out(batch, admin), "results": results, "headcount": headcount,
            "credentials_once": any("temp_password" in r for r in results)}


# --------------------------------------------------------------------------- history & downloads
def batch_out(b: ImportBatch, actor: User | None = None) -> dict:
    a = actor or b.actor
    return {"id": b.id, "created_at": iso_utc(b.created_at), "source": b.source, "filename": b.filename,
            "by": a.full_name if a else None, "total": b.total, "created": b.created, "updated": b.updated,
            "linked": b.linked, "skipped": b.skipped, "rejected": b.rejected}


@router.get("/batches", summary="Import history")
def batches(_: User = Depends(require_admin), db: Session = Depends(get_db), limit: int = Query(50, le=200)):
    return [batch_out(b) for b in db.scalars(select(ImportBatch).order_by(ImportBatch.id.desc()).limit(limit))]


def _batch(db: Session, bid: int) -> ImportBatch:
    b = db.get(ImportBatch, bid)
    if not b:
        raise HTTPException(404, "Import not found.")
    return b


@router.get("/batches/{bid}", summary="One import with per-row results (no passwords)")
def batch_detail(bid: int, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    b = _batch(db, bid)
    return {**batch_out(b), "results": b.results, "rejected_rows": len(b.rejected_rows or [])}


SUMMARY_HEAD = ["Row", "Status", "Employee ID", "Full Name", "E-mail", "Username", "Details"]


def _summary_rows(b: ImportBatch):
    return [[r.get("row"), r.get("status"), r.get("employee_code") or "", r.get("full_name") or "",
             r.get("email") or "", r.get("username") or "", r.get("message") or ""] for r in b.results or []]


@router.get("/batches/{bid}/summary.{fmt}", summary="Download the import summary (CSV or Excel)")
def batch_summary(bid: int, fmt: Literal["csv", "xlsx"], _: User = Depends(require_admin),
                  db: Session = Depends(get_db)):
    b = _batch(db, bid)
    rows = _summary_rows(b)
    if fmt == "csv":
        return _file(imp.to_csv(SUMMARY_HEAD, rows), f"import-{b.id}-summary.csv", "text/csv")
    meta = [["Import", f"#{b.id}"], ["Date (UTC)", iso_utc(b.created_at)], ["By", b.actor.full_name if b.actor else ""],
            ["Source", f"{b.source} {b.filename or ''}"], ["Total rows", b.total], ["Created", b.created],
            ["Updated", b.updated], ["Logins linked", b.linked], ["Skipped", b.skipped], ["Rejected", b.rejected]]
    return _file(imp.to_xlsx([("Summary", ["Item", "Value"], meta), ("Rows", SUMMARY_HEAD, rows)]),
                 f"import-{b.id}-summary.xlsx", XLSX)


@router.get("/batches/{bid}/rejected.{fmt}", summary="Download rejected rows with their errors (fix and re-import)")
def batch_rejected(bid: int, fmt: Literal["csv", "xlsx"], _: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    b = _batch(db, bid)
    head = ["Source Row"] + [f[1] for f in imp.FIELDS] + ["Errors"]
    rows = [[r["row"]] + [r["values"].get(k, "") for k in imp.FIELD_KEYS] + [r["errors"]] for r in b.rejected_rows or []]
    if fmt == "csv":
        return _file(imp.to_csv(head, rows), f"import-{b.id}-rejected-rows.csv", "text/csv")
    return _file(imp.to_xlsx([("Rejected rows", head, rows)]), f"import-{b.id}-rejected-rows.xlsx", XLSX)


def _employees(db: Session, batch_id: int | None, ids: str | None) -> list[Employee]:
    stmt = select(Employee).order_by(Employee.employee_code)
    if batch_id:
        b = _batch(db, batch_id)
        wanted = {r["employee_id"] for r in b.results or [] if r.get("employee_id") and r["status"] != "rejected"}
        stmt = stmt.where(Employee.id.in_(wanted or {-1}))
    elif ids:
        try:
            wanted = {int(x) for x in ids.split(",") if x.strip()}
        except ValueError:
            raise HTTPException(422, "ids must be comma-separated numbers.")
        stmt = stmt.where(Employee.id.in_(wanted or {-1}))
    else:
        stmt = stmt.where(Employee.is_active.is_(True))
    out = list(db.scalars(stmt))
    if len(out) > 2000:
        raise HTTPException(422, "Too many employees for one download (max 2000).")
    return out


@router.get("/exports/qr.zip", summary="Employee QR codes as a ZIP (all active, one import, or chosen ids)")
def export_qr(request: Request, batch_id: int | None = None, ids: str | None = None,
              _: User = Depends(require_admin), db: Session = Depends(get_db)):
    emps = _employees(db, batch_id, ids)
    if not emps:
        raise HTTPException(404, "No employees to export.")
    return _file(qr_zip(emps, lambda e: qr_url("e", e.qr_token, request)),
                 f"employee-qr-codes{f'-import-{batch_id}' if batch_id else ''}.zip", "application/zip")


@router.get("/exports/id-cards.zip", summary="Digital ID cards (PNG per employee + print-ready A4 PDF)")
def export_cards(request: Request, batch_id: int | None = None, ids: str | None = None,
                 _: User = Depends(require_admin), db: Session = Depends(get_db)):
    emps = _employees(db, batch_id, ids)
    if not emps:
        raise HTTPException(404, "No employees to export.")
    c = get_company(db)
    site = card_site(c.website)
    return _file(cards_zip(emps, c.name, lambda e: qr_url("e", e.qr_token, request), site, logo=card_logo(c)),
                 f"employee-id-cards{f'-import-{batch_id}' if batch_id else ''}.zip", "application/zip")


DIR_HEAD = ["Employee ID", "Full Name", "E-mail", "Phone", "Designation", "Department", "Branch", "Joining Date",
            "Username", "Status", "Profile QR link", "Photo"]


@router.get("/exports/directory.{fmt}", summary="Employee directory (CSV or Excel; formula-safe)")
def export_directory(fmt: Literal["csv", "xlsx"], request: Request, include_inactive: bool = False,
                     _: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(Employee).order_by(Employee.employee_code)
    if not include_inactive:
        stmt = stmt.where(Employee.is_active.is_(True))
    rows = [[e.employee_code, e.full_name, e.work_email or "", e.work_phone or "", e.designation, e.department,
             e.branch or "", e.joined_on.isoformat() if e.joined_on else "", e.user.username if e.user else "",
             "Active" if e.is_active else "Inactive", qr_url("e", e.qr_token, request),
             (public_base_url(request) + upload_url(e.photo_path)) if e.photo_path else ""] for e in db.scalars(stmt)]
    if fmt == "csv":
        return _file(imp.to_csv(DIR_HEAD, rows), "employee-directory.csv", "text/csv")
    return _file(imp.to_xlsx([("Directory", DIR_HEAD, rows)],
                             widths={"Directory": [12, 24, 30, 18, 24, 20, 16, 13, 18, 10, 48, 48]}),
                 "employee-directory.xlsx", XLSX)


# --------------------------------------------------------------------------- credentials
@router.post("/employees/{employee_id}/temporary-password",
             summary="Issue a new one-time temporary password (shown once; must be changed at next sign-in)")
def reissue(employee_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    e = db.get(Employee, employee_id)
    if not e or not e.user:
        raise HTTPException(404, "This employee has no login account.")
    u = e.user
    if u.id == admin.id:
        raise HTTPException(400, "Use Account → Change password for your own account.")
    pw = imp.temp_password(u.username, u.email)
    u.password_hash = imp.hash_password(pw)
    u.must_change_password = True
    u.temp_password_expires_at = now_utc() + timedelta(days=imp.TEMP_PASSWORD_DAYS)
    u.password_changed_at = now_utc()                     # signs out existing sessions
    from ..services import activation as _act
    _act.revoke_except(db, u.id)                          # outstanding activation links stop working
    audit(db, admin, "employee.temp_password_issued", f"Issued a temporary password for {u.username}",
          entity_type="employee", entity_id=e.id, request=request)
    db.commit()
    return {"username": u.username, "temp_password": pw, "expires_at": iso_utc(u.temp_password_expires_at),
            "full_name": e.full_name, "employee_code": e.employee_code}


@router.get("/stats", summary="Counts for the Employees page")
def stats(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {"employees": db.scalar(select(func.count(Employee.id))),
            "without_login": db.scalar(select(func.count(Employee.id)).where(Employee.user_id.is_(None))),
            "pending_password_change": db.scalar(select(func.count(User.id)).where(User.must_change_password.is_(True))),
            "imports": db.scalar(select(func.count(ImportBatch.id)))}
