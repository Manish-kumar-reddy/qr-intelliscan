"""Collect & Share Details: onboarding forms for employees or interns, reviewed and approved by an administrator.

Deterministic only - submitted personal details are never sent to any AI provider and never shown publicly.

Security model
- Only an administrator creates a form, and the form's *audience* (employee | intern) is fixed at creation.
  The account role is derived from that audience on the server. Nothing a respondent sends can choose a role:
  unknown keys (``role``, ``is_admin`` ...) are ignored.
- A submission never creates an account. Accounts, temporary passwords and QR identities are created only when an
  administrator approves it. Temporary passwords are returned once and stored only as bcrypt hashes.
- Revoking a link rotates its unguessable token, so the old link stops working at once.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import CollectionForm, Employee, FormSubmission, InternProfile, User
from . import activation
from . import employee_import as imp
from . import idgen
from . import onboarding_settings as ons
from . import photos
from .accounts import normalize_email, normalize_name

AUDIENCES = ("employee", "intern")
ROLE_FOR = {"employee": "employee", "intern": "intern"}      # the only place a role is chosen
MAX_PER_FORM = 5000
FIELD_STATES = ("required", "optional", "hidden")


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    locked: bool                 # always required (needed to create the account / identity)
    aliases: tuple[str, ...]
    help: str
    kind: str = "text"           # text | email | tel | date
    default: str = "optional"    # default state of an unlocked field


def _emp(key: str, kind: str = "text", locked: bool = False, default: str = "optional") -> FieldSpec:
    f = next(x for x in imp.FIELDS if x[0] == key)
    return FieldSpec(key, f[1], locked, f[3], f[4], kind, "required" if locked else default)


FIELDS: dict[str, list[FieldSpec]] = {
    "employee": [
        _emp("full_name", locked=True), _emp("email", "email", locked=True), _emp("phone", "tel"),
        _emp("designation", locked=True), _emp("department", locked=True), _emp("branch", default="hidden"),
        # Required for every new employee submission (existing records are never given an invented date).
        _emp("joining_date", "date", locked=True),
        _emp("blood_group", "select"),
    ],
    "intern": [
        FieldSpec("full_name", "Full Name", True, imp.FIELDS[0][3] + ("intern name",), "2-120 characters."),
        FieldSpec("email", "Email Address", True, imp.FIELDS[1][3] + ("intern email", "college email"),
                  "Valid e-mail; must be unique.", "email", "required"),
        FieldSpec("phone", "Phone Number", False, imp.FIELDS[2][3], "7-15 digits; + ( ) - and spaces allowed.", "tel"),
        _emp("department", locked=True),
        FieldSpec("designation", "Designation", True, imp.FIELDS[[x[0] for x in imp.FIELDS].index("designation")][3],
                  "For example Software Engineering Intern (2-120 characters).", "text", "required"),
        FieldSpec("joining_date", "Date of Joining", True,
                  ("date of joining", "joining date", "doj", "internship start", "start date", "joined on"),
                  "DD/MM/YYYY.", "date", "required"),
        FieldSpec("end_date", "Internship End Date", False,
                  ("internship end date", "end date", "internship end", "completion date", "last day", "end on"),
                  "DD/MM/YYYY; on or after the date of joining.", "date", "required"),
        FieldSpec("program", "Course / Program", False,
                  ("course", "program", "programme", "course name", "degree", "stream", "course program",
                   "course programme", "specialisation", "specialization"), "2-120 characters.", "text", "hidden"),
        FieldSpec("batch", "Batch / Year", False,
                  ("batch", "year", "batch year", "academic year", "semester", "class year", "section", "intake"),
                  "For example 2026 or 2nd year."),
        FieldSpec("institution", "College / Institution", False,
                  ("college", "institution", "school", "university", "institute", "college institution",
                   "college name", "school name"), "2-160 characters."),
        FieldSpec("roll_number", "Roll Number", False,
                  ("roll number", "roll no", "intern id", "registration number", "reg no", "registration no",
                   "enrollment number", "enrolment number", "admission number", "usn", "hall ticket"),
                  "Letters, digits, '/', '-' (up to 40)."),
        _emp("blood_group", "select"),
    ],
}
# The photo is a file, not a text value: it is configured like a field but stored on the submission itself.
PHOTO = FieldSpec("photo", "Profile Photo", False, (), "JPG, PNG or WebP, up to 5 MB. Cropped to a square.", "photo")
SPEC = {a: {f.key: f for f in fs} for a, fs in FIELDS.items()}


def all_fields(audience: str) -> list[FieldSpec]:
    return FIELDS[audience] + [PHOTO]


def office_locations(db: Session) -> list[str]:
    """Branch choices: the company's branches (Company page), then active attendance offices. No maps involved."""
    from ..models import CompanyInfo, OfficeLocation
    out: list[str] = []
    c = db.get(CompanyInfo, 1)
    for b in (c.branches if c and c.branches else []):
        name = str((b or {}).get("city") or "").strip() if isinstance(b, dict) else str(b).strip()
        if name and name.lower() not in {x.lower() for x in out}:
            out.append(name)
    for name in db.scalars(select(OfficeLocation.name).where(OfficeLocation.is_active.is_(True))):
        name = (name or "").strip()
        if name and name.lower() not in {x.lower() for x in out}:
            out.append(name)
    return out[:100]
ROLL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/ -]{0,39}$")


# --------------------------------------------------------------------------- configuration
def field_config(audience: str, requested: dict | None) -> dict[str, str]:
    """Locked fields are always required; unknown fields and invalid states are ignored."""
    out = {}
    for f in all_fields(audience):
        state = (requested or {}).get(f.key, f.default)
        out[f.key] = "required" if f.locked else (state if state in FIELD_STATES else f.default)
    return out


def visible_fields(form: CollectionForm, branches: list[str] | None = None) -> list[dict]:
    cfg = field_config(form.audience, form.field_config)
    out = []
    for f in all_fields(form.audience):
        if cfg[f.key] == "hidden":
            continue
        d = {"key": f.key, "label": f.label, "required": cfg[f.key] == "required", "locked": f.locked,
             "type": f.kind, "help": f.help}
        if f.key == "branch" and branches:
            d.update(type="select", options=branches, help="Choose your office location.")
        if f.key == "blood_group":
            d.update(type="select", options=list(imp.BLOOD_GROUPS),
                     help="Optional. Kept confidential: never shown on your public profile or ID card.")
        if f.key == "joining_date":
            d.update(help="Your first working day. Pick it from the calendar or type DD/MM/YYYY.")
        if f.key == "end_date":
            d.update(help="Last day of your internship. Pick it from the calendar or type DD/MM/YYYY.")
        out.append(d)
    return out


GOOGLE_FORM_RE = re.compile(r"^https://(docs\.google\.com/forms/d/(e/)?[\w-]{10,}/(viewform|formResponse)[^\s]*"
                            r"|forms\.gle/[\w-]{6,})$")


def check_google_form_url(url: str | None) -> str | None:
    url = (url or "").strip()
    if not url:
        return None
    if "/edit" in url:
        raise ValueError("That is the Google Form *editor* link - anyone with it could see every response. In "
                         "Google Forms press Send → link icon and paste the responder link (…/viewform or forms.gle).")
    if not GOOGLE_FORM_RE.match(url):
        raise ValueError("Paste the Google Form responder link: https://docs.google.com/forms/d/e/…/viewform or "
                         "https://forms.gle/….")
    return url


def check_sheet_url(url: str | None) -> str | None:
    url = (url or "").strip()
    if not url:
        return None
    if not re.match(r"^https://docs\.google\.com/spreadsheets/d/[\w-]{20,}", url):
        raise ValueError("Paste the link of the Google Sheet that receives the form's responses.")
    return url


# --------------------------------------------------------------------------- form state
def counts(db: Session, form_id: int) -> dict:
    rows = db.execute(select(FormSubmission.status, func.count()).where(FormSubmission.form_id == form_id)
                      .group_by(FormSubmission.status)).all()
    c = {"pending": 0, "approved": 0, "rejected": 0, **{s: n for s, n in rows}}
    c["received"] = c["pending"] + c["approved"] + c["rejected"]
    c["flagged"] = db.scalar(select(func.count()).select_from(FormSubmission).where(
        FormSubmission.form_id == form_id, FormSubmission.status == "pending",
        func.json_array_length(FormSubmission.duplicates) > 0)) or 0
    return c


def form_state(form: CollectionForm, received: int, now) -> tuple[bool, str | None]:
    if form.status != "open":
        return False, "This form has been closed by the administrator."
    if form.deadline and now >= form.deadline:
        return False, "The deadline for this form has passed."
    if form.max_responses and received >= form.max_responses:
        return False, "This form has reached its maximum number of responses."
    if received >= MAX_PER_FORM:
        return False, "This form cannot accept more responses."
    return True, None


# --------------------------------------------------------------------------- values
def _iso(d):
    return d.isoformat() if d else None


def normalise(audience: str, raw: dict, cfg: dict, branches: list[str] | None = None) -> tuple[dict, list[dict]]:
    """Clean every value. Returns (values, errors[{field, message}]). Hidden fields are dropped.

    `branches`: when given (built-in form), Branch must be one of the configured office locations. Imported files
    and Google responses keep whatever branch text they contain, as the bulk importer always has.
    """
    raw = {k: str(raw.get(k) or "").strip()[:imp.MAX_CELL] for k in SPEC[audience]}
    errors: list[dict] = []
    if audience == "employee":
        vals, errs, _ = imp.normalise({**raw, "employee_id": "", "username": "", "photo_url": ""})
        vals = {k: vals.get(k) for k in SPEC["employee"]}
        errors = [e for e in errs if e["field"] in SPEC["employee"]]
    else:
        vals = {}

        def run(field, fn):
            try:
                vals[field] = fn()
            except ValueError as exc:
                vals[field] = None
                errors.append({"field": field, "message": str(exc)})

        def name():
            if not raw["full_name"]:
                raise ValueError("Full name is required.")
            return imp._no_formula(normalize_name(raw["full_name"]), "Full name")

        def roll():
            v = re.sub(r"\s+", " ", raw["roll_number"])
            if not v:
                return None
            if not ROLL_RE.match(v):
                raise ValueError("Roll number may use letters, digits, '/', '-' and spaces (up to 40).")
            return v.upper()

        run("full_name", name)
        run("email", lambda: normalize_email(raw["email"], required=True))
        run("phone", lambda: imp.parse_phone(raw["phone"]))
        run("department", lambda: imp._text(raw["department"], "Department", 2, 120, False))
        run("designation", lambda: imp._text(raw["designation"], "Designation", 2, 120, False))
        run("joining_date", lambda: _iso(imp.parse_date(raw["joining_date"])))
        run("end_date", lambda: _iso(imp.parse_date(raw["end_date"])))
        run("blood_group", lambda: imp.parse_blood_group(raw["blood_group"]))
        if vals.get("joining_date") and vals.get("end_date") and vals["end_date"] < vals["joining_date"]:
            errors.append({"field": "end_date", "message": "The internship end date is before the date of joining."})
        run("program", lambda: imp._text(raw["program"], "Course / Program", 2, 120, False))
        run("batch", lambda: imp._text(raw["batch"], "Batch / Year", 1, 60, False))
        run("institution", lambda: imp._text(raw["institution"], "College / Institution", 2, 160, False))
        run("roll_number", roll)
    if branches and vals.get("branch") and cfg.get("branch") != "hidden":
        match = next((b for b in branches if b.lower() == vals["branch"].lower()), None)
        if match:
            vals["branch"] = match
        else:
            errors.append({"field": "branch", "message": "Choose one of the listed office locations."})
    for key, state in cfg.items():
        if key == PHOTO.key:
            continue
        if state == "hidden":
            vals[key] = None
            errors = [e for e in errors if e["field"] != key]
        elif state == "required" and not vals.get(key) and not any(e["field"] == key for e in errors):
            errors.append({"field": key, "message": f"{SPEC[audience][key].label} is required."})
    return vals, errors


def photo_errors(cfg: dict, has_photo: bool) -> list[dict]:
    if cfg.get(PHOTO.key) == "required" and not has_photo:
        return [{"field": "photo", "message": "A profile photo is required."}]
    return []


def evaluate(form: CollectionForm, raw: dict, has_photo: bool, branches: list[str] | None = None):
    """normalise() plus the photo rule -> (values, errors)."""
    cfg = field_config(form.audience, form.field_config)
    vals, errors = normalise(form.audience, raw, cfg, branches)
    return vals, errors + photo_errors(cfg, has_photo)


def _digits(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")[-10:]


def find_duplicates(db: Session, audience: str, vals: dict, *, exclude_id: int | None = None) -> list[dict]:
    """Flags (never blocks a respondent): the same person in another submission, or already registered."""
    flags: list[dict] = []
    email = (vals.get("email") or "").lower()
    phone = _digits(vals.get("phone"))
    roll = (vals.get("roll_number") or "").upper()
    subs = db.execute(select(FormSubmission.id, FormSubmission.reference, FormSubmission.values,
                             FormSubmission.status)
                      .join(CollectionForm).where(CollectionForm.audience == audience,
                                                  FormSubmission.status != "rejected")).all()
    for sid, ref, v, status in subs:
        if sid == exclude_id or not isinstance(v, dict):
            continue
        same = []
        if email and (v.get("email") or "").lower() == email:
            same.append("e-mail")
        if len(phone) >= 7 and _digits(v.get("phone")) == phone:
            same.append("phone number")
        if roll and (v.get("roll_number") or "").upper() == roll:
            same.append("roll number")
        if same:
            flags.append({"kind": "submission", "submission_id": sid, "reference": ref, "status": status,
                          "message": f"Same {' and '.join(same)} as submission {ref} ({status})."})
    if email:
        u = db.scalar(select(User).where(func.lower(User.email) == email))
        if u:
            flags.append({"kind": "account", "message": f"An account ({u.role}) with this e-mail already exists."})
        elif db.scalar(select(Employee.id).where(func.lower(Employee.work_email) == email)):
            flags.append({"kind": "employee", "message": "An employee record with this e-mail already exists."})
    if roll and db.scalar(select(InternProfile.id).where(InternProfile.roll_number == roll)):
        flags.append({"kind": "intern", "message": f"An intern with roll number {roll} is already registered."})
    return flags


def new_reference(db: Session) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        ref = "R-" + "".join(secrets.choice(alphabet) for _ in range(7))
        if not db.scalar(select(FormSubmission.id).where(FormSubmission.reference == ref)):
            return ref


def add_submission(db: Session, form: CollectionForm, raw: dict, *, source: str = "form",
                   source_ref: str | None = None, photo_path: str | None = None, photo_public: bool = True,
                   branches: list[str] | None = None) -> FormSubmission:
    vals, errors = evaluate(form, raw, bool(photo_path), branches)
    sub = FormSubmission(form_id=form.id, reference=new_reference(db), source=source, source_ref=source_ref,
                         values=vals, errors=errors, photo_path=photo_path, photo_public=photo_public,
                         duplicates=find_duplicates(db, form.audience, vals))
    db.add(sub)
    db.flush()
    # Flag the earlier copy too, so whichever one the administrator opens first shows the warning.
    for d in sub.duplicates:
        if d["kind"] == "submission":
            other = db.get(FormSubmission, d["submission_id"])
            if other and other.status == "pending":
                other.duplicates = [x for x in (other.duplicates or []) if x.get("submission_id") != sub.id] + [
                    {**{k: v for k, v in d.items() if k not in ("submission_id", "reference", "status")},
                     "submission_id": sub.id, "reference": sub.reference, "status": sub.status,
                     "message": d["message"].split(" as submission ")[0] + f" as submission {sub.reference} "
                                                                           f"({sub.status})."}]
    return sub


def refresh_related(db: Session, sub: FormSubmission) -> None:
    """Recompute the flags of pending submissions that point at `sub` (after it is approved, rejected or edited)."""
    ids = {d.get("submission_id") for d in sub.duplicates or [] if d.get("kind") == "submission"}
    for other in db.scalars(select(FormSubmission).where(FormSubmission.id.in_(ids or {-1}),
                                                        FormSubmission.status == "pending")):
        other.duplicates = find_duplicates(db, other.form.audience, other.values or {}, exclude_id=other.id)


def row_ref(prefix: str, row: list[str]) -> str:
    return f"{prefix}:" + hashlib.sha256("\x1f".join(row).encode()).hexdigest()[:40]


def suggest_mapping(audience: str, columns: list[str]) -> dict[str, str | None]:
    """Same matching rules as the bulk importer, for this audience's fields."""
    fields = [(f.key, f.label, f.locked, f.aliases, f.help) for f in FIELDS[audience]]
    scored = []
    for col in columns:
        n = imp._norm_header(col)
        if not n or n == "timestamp":
            continue
        for key, label, _, aliases, _ in fields:
            for a in (imp._norm_header(label),) + tuple(aliases):
                if n == a:
                    scored.append((100 + len(a), col, key))
                elif len(a) > 2 and re.search(rf"\b{re.escape(a)}\b", n):
                    scored.append((len(a), col, key))
    scored.sort(key=lambda t: -t[0])
    mapping: dict[str, str | None] = {f[0]: None for f in fields}
    used = set()
    for _, col, key in scored:
        if mapping[key] is None and col not in used:
            mapping[key] = col
            used.add(col)
    return mapping


def rows_to_raw(audience: str, columns: list[str], rows: list[list[str]]) -> tuple[list[tuple[list[str], dict]], list[str]]:
    """-> ([(row, raw_values)], missing required columns)."""
    mapping = suggest_mapping(audience, columns)
    # A missing Date of Joining column does not reject the file: each row is flagged instead, and the administrator
    # adds the date while reviewing (approval stays blocked until then). Other required columns must exist.
    missing = [SPEC[audience][k].label for k, c in mapping.items()
               if c is None and SPEC[audience][k].locked and k != "joining_date"]
    idx = {c: i for i, c in enumerate(columns)}
    out = [(r, {k: (r[idx[c]] if c is not None and idx[c] < len(r) else "") for k, c in mapping.items()})
           for r in rows]
    return out, missing


# --------------------------------------------------------------------------- templates
def template(audience: str) -> tuple[list[str], list[list[str]]]:
    heads = [f.label for f in FIELDS[audience]]
    instructions = [[f.label, "Mandatory" if f.locked else "Optional", f.help, ", ".join(f.aliases[:5])]
                    for f in FIELDS[audience]]
    who = "employee" if audience == "employee" else "intern"
    instructions += [["", "", "", ""],
                     ["Notes", "", f"One {who} per row. Do not add passwords - a temporary password is issued after "
                                   "an administrator approves the details.", ""],
                     ["", "", "Return the filled file to your administrator. Nothing is created until they approve it.",
                      ""]]
    return heads, instructions


# --------------------------------------------------------------------------- approval
def blockers(db: Session, sub: FormSubmission) -> tuple[dict, list[str]]:
    """Fresh, server-side checks at approval time. Any message blocks the approval."""
    form = sub.form
    vals, errors = evaluate(form, sub.values or {}, bool(sub.photo_path))
    out = [e["message"] for e in errors]
    email = vals.get("email")
    if email:
        u = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if u:
            out.append(f"An account with this e-mail already exists ({u.username}). Existing records are never "
                       "overwritten - reject this submission or update the existing record instead.")
        elif form.audience == "employee" and db.scalar(select(Employee.id).where(
                func.lower(Employee.work_email) == email.lower())):
            out.append("An employee with this e-mail already exists. Use Bulk import → Update / Link account "
                       "for existing employees.")
    if form.audience == "intern" and vals.get("roll_number") and db.scalar(
            select(InternProfile.id).where(InternProfile.roll_number == vals["roll_number"])):
        out.append(f"An intern with roll number {vals['roll_number']} is already registered.")
    return vals, out


def approve(db: Session, subs: list[FormSubmission], admin: User, cleanup: list[str] | None = None) -> list[dict]:
    """Create accounts and QR identities for pending submissions. Caller holds imp.commit_lock and commits.

    Each submission is checked again on the server; one that fails is left pending with the reason, and the
    others still go through. Returns per-submission results; temporary passwords appear only here.
    """
    taken = {u.lower() for u in db.scalars(select(User.username))}
    used_codes: dict[str, set[str]] = {"employee": set(), "intern": set()}
    emails_now: set[str] = set()
    results, plan = [], []
    for sub in subs:
        base = {"id": sub.id, "reference": sub.reference, "full_name": (sub.values or {}).get("full_name")}
        if sub.status != "pending":
            results.append({**base, "status": "skipped", "message": f"Already {sub.status}."})
            continue
        vals, problems = blockers(db, sub)
        if vals.get("email") and vals["email"].lower() in emails_now:
            problems.append("Another submission with this e-mail is being approved in the same batch.")
        if problems:
            sub.errors = [{"field": "", "message": p} for p in problems]
            results.append({**base, "status": "blocked", "message": " ".join(problems)})
            continue
        emails_now.add(vals["email"].lower())
        plan.append((sub, vals, base))
    settings = ons.get(db)
    use_activation = settings["credential_method"] == "activation"
    # IDs first (the ID is also the username), then passwords: hashed in parallel for the temporary-password
    # method; the activation method stores an unusable hash until the person chooses a password.
    rows = []
    for sub, vals, base in plan:
        audience = sub.form.audience
        code = idgen.allocate(db, audience, check_username=settings["username_from_id"], reserved=used_codes[audience])
        if settings["username_from_id"] and code.lower() not in taken:
            uname = code.lower()
            taken.add(uname)
        else:
            uname = imp.username_for(vals["full_name"], taken)
        rows.append((sub, vals, base, code, uname, None if use_activation else imp.temp_password(uname, vals["email"])))
    hashes = imp.hash_many([r[5] for r in rows if r[5]])
    hashes = iter(hashes)
    expires = imp_now() + timedelta(days=imp.TEMP_PASSWORD_DAYS)
    for sub, vals, base, code, uname, pw in rows:
        audience = sub.form.audience
        if pw:
            user = User(username=uname, full_name=vals["full_name"], email=vals["email"], role=ROLE_FOR[audience],
                        password_hash=next(hashes), must_change_password=True, temp_password_expires_at=expires)
        else:
            user = User(username=uname, full_name=vals["full_name"], email=vals["email"], role=ROLE_FOR[audience],
                        password_hash=activation.unusable_hash(), must_change_password=False)
        db.add(user)
        db.flush()
        if audience == "employee":
            e = Employee(employee_code=code, user_id=user.id, full_name=vals["full_name"],
                         designation=vals["designation"], department=vals["department"], branch=vals.get("branch"),
                         work_email=vals["email"], work_phone=vals.get("phone"),
                         joined_on=date.fromisoformat(vals["joining_date"]) if vals.get("joining_date") else None,
                         blood_group=vals.get("blood_group"))
            if sub.photo_path:
                e.photo_path = photos.publish(sub.photo_path, "employees")
            e.show_photo_public = bool(sub.photo_public)
            db.add(e)
            db.flush()
            sub.employee_id = e.id
        else:
            s = InternProfile(user_id=user.id, intern_code=code, full_name=vals["full_name"],
                               program=vals.get("program") or "", batch=vals.get("batch"),
                               institution=vals.get("institution"), roll_number=vals.get("roll_number"),
                               phone=vals.get("phone"), department=vals.get("department"),
                               designation=vals.get("designation"),
                               joined_on=date.fromisoformat(vals["joining_date"]) if vals.get("joining_date") else None,
                               end_on=date.fromisoformat(vals["end_date"]) if vals.get("end_date") else None,
                               blood_group=vals.get("blood_group"), show_photo_public=bool(sub.photo_public))
            if sub.photo_path:
                s.photo_path = photos.publish(sub.photo_path, "interns")
            db.add(s)
            db.flush()
            sub.intern_id = s.id
        if sub.photo_path and cleanup is not None:
            cleanup.append(sub.photo_path)         # private copy: deleted by the caller after commit
        sub.photo_path = None
        sub.values = vals
        sub.errors = []
        sub.status = "approved"
        sub.user_id = user.id
        sub.reviewed_by = admin.id
        sub.reviewed_at = imp_now()
        out = {**base, "status": "approved", "role": user.role, "code": code, "username": uname, "user_id": user.id,
               "submission_id": sub.id, "credential_method": "temporary_password" if pw else "activation",
               "message": f"{'Employee' if audience == 'employee' else 'Intern'} account and QR identity created"}
        if pw:
            out["temp_password"] = pw
        results.append(out)
    db.flush()
    for sub, *_ in plan:
        refresh_related(db, sub)
    return results


def imp_now():
    from ..utils import now_utc
    return now_utc()


def identities(db: Session, form: CollectionForm, ids: list[int] | None = None):
    """Approved identities of a form as card-ready objects: (objects, url kind)."""
    stmt = select(FormSubmission).where(FormSubmission.form_id == form.id, FormSubmission.status == "approved")
    if ids:
        stmt = stmt.where(FormSubmission.id.in_(ids))
    subs = list(db.scalars(stmt))
    if form.audience == "employee":
        emp_ids = [s.employee_id for s in subs if s.employee_id]
        return list(db.scalars(select(Employee).where(Employee.id.in_(emp_ids or [-1]))
                               .order_by(Employee.employee_code))), "e"
    stu_ids = [s.intern_id for s in subs if s.intern_id]
    out = []
    for p in db.scalars(select(InternProfile).where(InternProfile.id.in_(stu_ids or [-1]))
                        .order_by(InternProfile.intern_code)):
        out.append(intern_card(p))
    return out, "s"


def intern_card(p: InternProfile) -> SimpleNamespace:
    """Adapter so the ID-card renderer can draw an intern card (emerald theme)."""
    dept = p.department or " · ".join(x for x in (p.batch, p.institution) if x) or "Internship"
    return SimpleNamespace(employee_code=p.intern_code, full_name=p.full_name,
                           designation=p.designation or p.program or "Intern", department=dept,
                           joined_on=p.joined_on, end_on=p.end_on, photo_path=p.photo_path, qr_token=p.qr_token)


# --------------------------------------------------------------------------- throttle (public submissions)
class SubmitThrottle:
    """At most `limit` submissions per client address per form in `window` seconds (in memory).

    Generous on purpose: a whole classroom on one Wi-Fi (or behind one proxy) shares a single address. The form's
    own response limit and deadline are the hard caps; this only slows down a script hammering the link.
    """

    def __init__(self, limit: int = 30, window: int = 600):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)

    def hit(self, request: Request, form_id: int) -> None:
        ip = request.client.host if request.client else "?"
        q = self.hits[f"{ip}:{form_id}"]
        now = time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many submissions from this device. Please try again in a few minutes.")
        q.append(now)

    def reset(self) -> None:
        self.hits.clear()


submit_throttle = SubmitThrottle()
