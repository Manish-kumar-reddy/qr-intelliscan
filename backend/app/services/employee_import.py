"""Bulk employee import: parsing, column mapping, validation, onboarding and safe exports.

Deterministic data processing only - spreadsheet contents and personal data are never sent to any AI provider.

Flow: parse (CSV / XLSX / Google Sheet) -> map columns -> validate (preview, editable) -> commit (one transaction).
Commit re-validates everything server-side; the client's preview is never trusted.
"""
from __future__ import annotations

import csv
import io
import re
import secrets
import string
import threading
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Employee, User
from ..security import hash_password, password_problems
from .accounts import normalize_email, normalize_name, normalize_username

MAX_BYTES = 5 * 1024 * 1024          # uploaded file
MAX_UNZIPPED = 60 * 1024 * 1024      # xlsx zip-bomb guard
MAX_ROWS = 1000
MAX_COLS = 60
MAX_CELL = 500
TEMP_PASSWORD_DAYS = 7

# field, label, required, aliases (normalised header text), help
FIELDS: list[tuple[str, str, bool, tuple[str, ...], str]] = [
    ("full_name", "Full Name", True,
     ("full name", "name", "employee name", "your name", "candidate name", "name of employee", "fullname",
      "first and last name"), "2-120 characters."),
    ("email", "Email Address", True,
     ("email address", "email", "e mail", "mail", "work email", "official email", "email id", "mail id",
      "company email", "e mail address"), "Valid e-mail; must be unique."),
    ("phone", "Phone Number", False,
     ("phone number", "phone", "mobile", "mobile number", "mobile no", "contact", "contact number", "cell",
      "whatsapp", "whatsapp number", "phone no", "telephone"), "7-15 digits; + ( ) - and spaces allowed."),
    ("designation", "Designation", True,
     ("designation", "job role", "role", "job title", "title", "position", "post"), "2-120 characters."),
    ("department", "Department", True,
     ("department", "dept", "team", "division", "function"), "2-80 characters."),
    ("branch", "Branch", False,
     ("branch", "location", "office", "city", "work location", "office location", "branch office", "site"),
     "Optional office / city."),
    ("joining_date", "Date of Joining", False,
     ("joining date", "date of joining", "doj", "joined on", "start date", "join date", "joining"),
     "YYYY-MM-DD or DD/MM/YYYY (Excel dates are read automatically)."),
    ("blood_group", "Blood Group", False,
     ("blood group", "blood type", "blood"),
     "Optional: A+, A-, B+, B-, AB+, AB-, O+, O-, Unknown or Prefer not to disclose. Confidential."),
    ("employee_id", "Employee ID", False,
     ("employee id", "emp id", "employee code", "emp code", "staff id", "employee number", "emp no", "id"),
     "Optional; letters, digits and '-'. Generated in the configured format (e.g. AISEMP1001) when empty."),
    ("username", "Username", False,
     ("username", "user name", "login", "login id", "user id"),
     "Optional; generated from the name when empty."),
    ("photo_url", "Profile Photo", False,
     ("profile photo", "photo", "picture", "image", "photo url", "profile picture", "upload your photo"),
     "Optional Google Drive link from a Google Form upload (imported through the Google Sheets connection)."),
]
FIELD_KEYS = [f[0] for f in FIELDS]
REQUIRED = [f[0] for f in FIELDS if f[2]]
LABEL = {f[0]: f[1] for f in FIELDS}

SAMPLE_ROWS = [
    ["Aarav Sharma", "aarav.sharma@example.com", "+91 98450 12345", "Software Engineer", "Engineering",
     "Hyderabad", "2026-01-05", "O+", "", "", ""],
    ["Meera Iyer", "meera.iyer@example.com", "+91 99860 54321", "HR Executive", "Human Resources",
     "Bengaluru", "15/02/2026", "", "AISEMP2001", "meera.iyer", ""],
    ["Rahul Verma", "rahul.verma@example.com", "", "Sales Manager", "Sales", "", "", "", "", "", ""],
]


class ImportFileError(ValueError):
    """Unsupported, malformed or too large file (shown to the administrator as-is)."""


# --------------------------------------------------------------------------- parsing
def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = str(v).replace("\x00", "").strip()
    return s[:MAX_CELL]


def _table(raw_rows: list[list]) -> tuple[list[str], list[list[str]]]:
    rows = [[_cell(c) for c in r] for r in raw_rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        raise ImportFileError("The file has no data. Add a header row and at least one employee.")
    header = rows[0]
    while header and not header[-1]:
        header.pop()
    if not header:
        raise ImportFileError("The first row must contain column headers.")
    if len(header) > MAX_COLS:
        raise ImportFileError(f"Too many columns ({len(header)}); the limit is {MAX_COLS}.")
    seen: dict[str, int] = {}
    cols = []
    for i, h in enumerate(header):
        h = h or f"Column {i + 1}"
        seen[h.lower()] = seen.get(h.lower(), 0) + 1
        cols.append(h if seen[h.lower()] == 1 else f"{h} ({seen[h.lower()]})")
    data = [(r + [""] * len(cols))[:len(cols)] for r in rows[1:]]
    if not data:
        raise ImportFileError("The file has a header row but no employee rows.")
    if len(data) > MAX_ROWS:
        raise ImportFileError(f"The file has {len(data)} rows; import at most {MAX_ROWS} at a time.")
    return cols, data


def parse_csv(raw: bytes) -> tuple[list[str], list[list[str]]]:
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ImportFileError("This does not look like a CSV text file.")
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ImportFileError("The CSV file's text encoding could not be read. Save it as UTF-8 CSV.")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise ImportFileError(f"The CSV file is malformed: {exc}") from None
    return _table(rows)


def xlsx_sheets(raw: bytes):
    if not raw.startswith(b"PK\x03\x04"):
        raise ImportFileError("This is not a valid .xlsx file. Old .xls files must be saved as .xlsx or CSV.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise ImportFileError("The Excel file expands to more data than allowed.")
            if "xl/workbook.xml" not in z.namelist():
                raise ImportFileError("This .xlsx file has no workbook - it may be corrupted.")
    except zipfile.BadZipFile:
        raise ImportFileError("The Excel file is corrupted or not a real .xlsx file.") from None
    import openpyxl                    # uses defusedxml when installed (it is: requirements.txt)
    try:
        return openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:          # openpyxl raises many types for broken files
        raise ImportFileError(f"The Excel file could not be read ({type(exc).__name__}).") from None


def parse_xlsx(raw: bytes, sheet: str | None = None) -> tuple[list[str], list[list[str]], list[str], str]:
    wb = xlsx_sheets(raw)
    names = list(wb.sheetnames)
    data_sheets = [n for n in names if n.strip().lower() not in ("instructions", "readme", "help")] or names
    name = sheet if sheet in names else data_sheets[0]
    ws = wb[name]
    raw_rows = []
    for i, r in enumerate(ws.iter_rows(values_only=True)):
        if i > MAX_ROWS + 50:
            raise ImportFileError(f"The sheet has more than {MAX_ROWS} rows; import at most {MAX_ROWS} at a time.")
        raw_rows.append(list(r[:MAX_COLS + 1]))
    wb.close()
    cols, data = _table(raw_rows)
    return cols, data, names, name


def parse_upload(filename: str, raw: bytes, sheet: str | None = None) -> dict:
    name = (filename or "").strip()
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if len(raw) > MAX_BYTES:
        raise ImportFileError("The file is larger than 5 MB.")
    if not raw:
        raise ImportFileError("The file is empty.")
    if ext == "csv":
        cols, rows = parse_csv(raw)
        return {"source": "csv", "filename": name, "columns": cols, "rows": rows, "sheets": [], "sheet": None,
                "mapping": suggest_mapping(cols)}
    if ext == "xlsx":
        cols, rows, sheets, chosen = parse_xlsx(raw, sheet)
        return {"source": "xlsx", "filename": name, "columns": cols, "rows": rows, "sheets": sheets,
                "sheet": chosen, "mapping": suggest_mapping(cols)}
    if ext in ("xls", "xlsm", "ods", "numbers"):
        raise ImportFileError(f".{ext} files are not supported. Save the sheet as .xlsx or .csv.")
    raise ImportFileError("Unsupported file type. Upload a .csv or .xlsx file.")


# --------------------------------------------------------------------------- column mapping
_FILLER = re.compile(r"\b(what is|what's|enter|please|provide|your|the|of employee|if any|if already assigned|"
                     r"optional|required|mandatory)\b")


def _norm_header(h: str) -> str:
    h = unicodedata.normalize("NFKD", h).encode("ascii", "ignore").decode().lower()
    h = re.sub(r"\(.*?\)|\[.*?\]", " ", h)
    h = re.sub(r"[^a-z0-9]+", " ", h)
    h = _FILLER.sub(" ", h)
    return re.sub(r"\s+", " ", h).strip()


def suggest_mapping(columns: list[str]) -> dict[str, str | None]:
    """field -> column. Exact alias matches win, then the longest alias contained in the header."""
    scored = []
    for col in columns:
        n = _norm_header(col)
        if not n or n == "timestamp":
            continue
        for key, label, _, aliases, _ in FIELDS:
            for a in (_norm_header(label),) + aliases:
                if n == a:
                    scored.append((100 + len(a), col, key))
                elif re.search(rf"\b{re.escape(a)}\b", n) and len(a) > 2:
                    scored.append((len(a), col, key))
    scored.sort(key=lambda t: -t[0])
    mapping: dict[str, str | None] = {k: None for k in FIELD_KEYS}
    used = set()
    for _, col, key in scored:
        if mapping[key] is None and col not in used:
            mapping[key] = col
            used.add(col)
    return mapping


def apply_mapping(columns: list[str], rows: list[list[str]], mapping: dict) -> list[dict]:
    idx = {c: i for i, c in enumerate(columns)}
    out = []
    for n, r in enumerate(rows):
        rec = {"row": n + 2}                    # spreadsheet row number (header is row 1)
        for k in FIELD_KEYS:
            col = mapping.get(k)
            rec[k] = r[idx[col]] if col in idx and idx[col] < len(r) else ""
        out.append(rec)
    return out


# --------------------------------------------------------------------------- value normalisation
PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,24}$")
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,31}$")
DRIVE_ID = re.compile(r"(?:id=|/d/)([\w-]{20,})")


def _no_formula(v: str, label: str) -> str:
    if v[:1] in ("=", "@"):
        raise ValueError(f"{label} looks like a spreadsheet formula ('{v[:20]}').")
    if re.search(r"[<>{}\\]", v):
        raise ValueError(f"{label} contains characters that are not allowed (< > {{ }} \\).")
    return v


def _text(v: str, label: str, lo: int, hi: int, required: bool) -> str | None:
    v = re.sub(r"\s+", " ", (v or "").strip())
    if not v:
        if required:
            raise ValueError(f"{label} is required.")
        return None
    if not lo <= len(v) <= hi:
        raise ValueError(f"{label} must be {lo}-{hi} characters.")
    return _no_formula(v, label)


def parse_phone(v: str) -> str | None:
    v = (v or "").strip().lstrip("'")
    if not v:
        return None
    digits = re.sub(r"\D", "", v)
    if not PHONE_RE.match(v) or not 7 <= len(digits) <= 15:
        raise ValueError(f"Invalid phone number '{v[:30]}' (7-15 digits; + ( ) - and spaces allowed).")
    return re.sub(r"\s+", " ", v)


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                           "nov", "dec"))}


def USERNAME_OK(v: str) -> bool:  # noqa: N802 - used like a constant predicate
    from .accounts import USERNAME_RE
    return bool(USERNAME_RE.match(v))


BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-", "Unknown", "Prefer not to disclose")


def parse_blood_group(v: str | None) -> str | None:
    """Canonical blood group from common spellings ("b positive", "AB -ve", "o+"); empty stays empty."""
    t = re.sub(r"\s+", " ", (v or "").strip()).lower()
    if not t:
        return None
    if t in ("unknown", "not known", "don't know", "dont know", "not sure"):
        return "Unknown"
    if t.replace("'", "") in ("prefer not to disclose", "prefer not to say", "do not disclose", "not disclosed",
                              "rather not say"):
        return "Prefer not to disclose"
    m = re.fullmatch(r"(ab|a|b|o)\s*(\+|-|\+ve|-ve|positive|negative|pos|neg|ve\+|ve-)", t.replace("(", "")
                     .replace(")", "").replace(" group", ""))
    if not m:
        raise ValueError("Blood group must be A+, A-, B+, B-, AB+, AB-, O+, O-, Unknown or Prefer not to disclose.")
    sign = "+" if m.group(2) in ("+", "+ve", "positive", "pos", "ve+") else "-"
    return m.group(1).upper() + sign


def parse_date(v: str, order: str = "DMY") -> date | None:
    v = (v or "").strip()
    if not v:
        return None
    d = None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", v)
    if m:
        y, mo, da = map(int, m.groups())
        d = (y, mo, da)
    m = m or re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:\s.*)?", v)
    if m and d is None:
        a, b, y = map(int, m.groups())
        y = y + 2000 if y < 100 else y
        if a > 12 >= b:
            d = (y, b, a)
        elif b > 12 >= a:
            d = (y, a, b)
        else:
            d = (y, b, a) if order == "DMY" else (y, a, b)
    if d is None:
        m = re.fullmatch(r"(\d{1,2})[\s-]([A-Za-z]{3,9})[\s,-]+(\d{4})", v) or None
        if m:
            mo = _MONTHS.get(m.group(2)[:3].lower())
            d = (int(m.group(3)), mo, int(m.group(1))) if mo else None
    if d is None and re.fullmatch(r"\d{5}(\.0+)?", v):           # Excel serial date stored as a number
        try:
            x = date(1899, 12, 30) + timedelta(days=int(float(v)))
            d = (x.year, x.month, x.day)
        except OverflowError:
            d = None
    try:
        out = date(*d) if d else None
    except (TypeError, ValueError):
        out = None
    if not out:
        raise ValueError(f"Invalid date '{v[:30]}'. Use YYYY-MM-DD or DD/MM/YYYY.")
    if out.year < 1950 or out > date.today() + timedelta(days=366):
        raise ValueError(f"Joining date {out.isoformat()} is out of range.")
    return out


def normalise(rec: dict, order: str = "DMY") -> tuple[dict, list[dict], list[str]]:
    """Returns (values, errors[{field, message}], warnings)."""
    vals: dict = {}
    errors: list[dict] = []
    warnings: list[str] = []

    def run(field, fn):
        try:
            vals[field] = fn()
        except ValueError as exc:
            vals[field] = None
            errors.append({"field": field, "message": str(exc)})

    raw = {k: str(rec.get(k) or "").strip()[:MAX_CELL] for k in FIELD_KEYS}
    def name():
        if not raw["full_name"]:
            raise ValueError("Full name is required.")
        return _no_formula(normalize_name(raw["full_name"]), "Full name")
    run("full_name", name)
    run("email", lambda: normalize_email(raw["email"], required=True))
    run("phone", lambda: parse_phone(raw["phone"]))
    run("designation", lambda: _text(raw["designation"], "Designation", 2, 120, True))
    run("department", lambda: _text(raw["department"], "Department", 2, 80, True))
    run("branch", lambda: _text(raw["branch"], "Branch", 2, 120, False))
    run("joining_date", lambda: parse_date(raw["joining_date"], order))
    run("blood_group", lambda: parse_blood_group(raw["blood_group"]))

    def code():
        v = raw["employee_id"].upper().replace(" ", "")
        if not v:
            return None
        if not CODE_RE.match(v):
            raise ValueError(f"Invalid employee ID '{raw['employee_id'][:32]}' (letters, digits and '-', 2-32).")
        return v
    run("employee_id", code)
    run("username", lambda: normalize_username(raw["username"]) if raw["username"] else None)
    photo = raw["photo_url"]
    vals["photo_url"] = None
    if photo:
        if DRIVE_ID.search(photo) and "google.com" in photo:
            vals["photo_url"] = photo.split(",")[0].strip()
        else:
            warnings.append("Profile photo link ignored - only Google Drive uploads from a Google Form are "
                            "imported; upload other photos on the employee's profile.")
    if isinstance(vals.get("joining_date"), date):
        vals["joining_date"] = vals["joining_date"].isoformat()
    return vals, errors, warnings


# --------------------------------------------------------------------------- validation
class _Lookup:
    """Existing records, loaded once per validation (500 rows -> a handful of queries)."""

    def __init__(self, db: Session):
        self.by_code = {e.employee_code.upper(): e for e in db.scalars(select(Employee))}
        self.by_email: dict[str, Employee] = {}
        for e in self.by_code.values():
            if e.work_email:
                self.by_email.setdefault(e.work_email.lower(), e)
        self.users_by_email = {u.email.lower(): u for u in db.scalars(select(User).where(User.email.is_not(None)))
                               if u.email}
        self.usernames = {u.lower() for u in db.scalars(select(User.username))}
        self.users_by_name = {u.username.lower(): u for u in db.scalars(select(User))}


def validate_records(db: Session, records: list[dict], order: str = "DMY") -> dict:
    look = _Lookup(db)
    first: dict[tuple, int] = {}
    out = []
    for rec in records[:MAX_ROWS]:
        row = int(rec.get("row") or len(out) + 2)
        vals, errors, warnings = normalise(rec, order)
        status, match, dup_of = "new", None, None

        # In-file duplicates: the first occurrence wins; later ones are skipped.
        for key in ("email", "employee_id", "username"):
            v = vals.get(key)
            if not v:
                continue
            k = (key, v.lower())
            if k in first and dup_of is None:
                dup_of = first[k]
                errors.append({"field": key, "message": f"Duplicate of row {dup_of} (same {LABEL[key].lower()})."})
            first.setdefault(k, row)

        # Existing records.
        if not errors or dup_of:
            e_code = look.by_code.get((vals.get("employee_id") or "").upper()) if vals.get("employee_id") else None
            email = (vals.get("email") or "").lower()
            e_mail = look.by_email.get(email)
            u_mail = look.users_by_email.get(email)
            if u_mail and u_mail.employee and not e_mail:
                e_mail = u_mail.employee
            if e_code and e_mail and e_code.id != e_mail.id:
                errors.append({"field": "employee_id", "message": f"Employee ID {e_code.employee_code} belongs to "
                               f"{e_code.full_name}, but this e-mail belongs to {e_mail.full_name}."})
            existing = e_code or e_mail
            if existing:
                user = db.get(User, existing.user_id) if existing.user_id else None
                if u_mail and existing.user_id != u_mail.id and not (u_mail.employee and u_mail.employee.id == existing.id):
                    if u_mail.employee is None:
                        errors.append({"field": "email", "message": f"This e-mail is used by the {u_mail.role} "
                                       f"login '{u_mail.username}'."})
                match = {"employee_id": existing.id, "employee_code": existing.employee_code,
                         "full_name": existing.full_name, "has_account": bool(user),
                         "username": user.username if user else None, "is_active": existing.is_active}
                status = "existing"
            elif u_mail:
                errors.append({"field": "email", "message": f"This e-mail is already used by the {u_mail.role} "
                               f"login '{u_mail.username}'."})
            uname = vals.get("username")
            if uname and uname in look.usernames:
                owner = look.users_by_name.get(uname)
                if not (match and owner and match.get("username") == owner.username):
                    if match and match["has_account"]:
                        warnings.append(f"Username '{uname}' ignored: the existing account keeps its username.")
                    else:
                        errors.append({"field": "username", "message": f"Username '{uname}' is already taken."})
        if dup_of:
            status = "duplicate"
        elif errors:
            status = "invalid"
        actions = ["skip"]
        if status == "existing":
            actions += ["update"] + (["link", "update_link"] if not match["has_account"] else [])
        out.append({"row": row, "values": vals, "raw": {k: str(rec.get(k) or "") for k in FIELD_KEYS},
                    "errors": errors, "warnings": warnings, "status": status, "match": match,
                    "duplicate_of": dup_of, "actions": actions if status == "existing" else [],
                    "default_action": "skip" if status == "existing" else ("create" if status == "new" else "reject")})
    counts = {s: sum(1 for r in out if r["status"] == s) for s in ("new", "existing", "duplicate", "invalid")}
    summary = {"total": len(out), "valid": counts["new"] + counts["existing"], "new": counts["new"],
               "existing": counts["existing"], "duplicate": counts["duplicate"] + counts["existing"],
               "in_file_duplicates": counts["duplicate"], "invalid": counts["invalid"], "ready": counts["new"]}
    return {"rows": out, "summary": summary}


# --------------------------------------------------------------------------- onboarding helpers
_ALPHABET = string.ascii_letters + string.digits
_SYMBOLS = "!@#$%*?-_"


def temp_password(username: str, email: str | None) -> str:
    """16 characters from a CSPRNG with upper, lower, digit and symbol; checked against the password policy."""
    while True:
        chars = [secrets.choice(string.ascii_uppercase), secrets.choice(string.ascii_lowercase),
                 secrets.choice(string.digits), secrets.choice(_SYMBOLS)]
        chars += [secrets.choice(_ALPHABET + _SYMBOLS) for _ in range(12)]
        secrets.SystemRandom().shuffle(chars)
        pw = "".join(chars)
        if not password_problems(pw, username, email):
            return pw


def username_for(name: str, taken: set[str]) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    parts = re.findall(r"[a-z0-9]+", ascii_name) or ["employee"]
    base = ".".join([parts[0], parts[-1]] if len(parts) > 1 else parts)[:40]
    if len(base) < 3:
        base = (base + ".emp")[:40]
    cand, n = base, 1
    while cand in taken:
        n += 1
        cand = f"{base}{n}"
    taken.add(cand)
    return cand


def next_codes(db: Session, reserved: set[str] | None = None):
    """Generator of unused employee IDs in the configured format (AISEMP1001 ...). `reserved`: IDs typed in the
    same file, which must not be handed out again. Concurrency-safe (see services/idgen.py)."""
    from . import idgen
    reserved = {c.upper() for c in (reserved or set())}
    while True:
        yield idgen.allocate(db, "employee", check_username=False, reserved=reserved)


def hash_many(passwords: list[str]) -> list[str]:
    """bcrypt is deliberately slow (~0.25 s); hash in parallel threads (bcrypt releases the GIL)."""
    if not passwords:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(hash_password, passwords))


commit_lock = threading.Lock()       # one import at a time per process: no duplicate codes / usernames in a race


# --------------------------------------------------------------------------- safe exports
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(v) -> str:
    """OWASP CSV-injection defence: a cell that a spreadsheet would evaluate is prefixed with an apostrophe."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(_FORMULA_START) else s


def to_csv(headers: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([csv_safe(h) for h in headers])
    for r in rows:
        w.writerow([csv_safe(c) for c in r])
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(sheets: list[tuple[str, list[str], list[list]]], *, widths: dict[str, list[int]] | None = None) -> bytes:
    """Every string is written as a literal text cell (never a formula), so exported data cannot execute."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill

    wb = Workbook(write_only=True)
    for title, headers, rows in sheets:
        ws = wb.create_sheet(title[:31])
        for i, w in enumerate((widths or {}).get(title, [])):
            ws.column_dimensions[chr(65 + i)].width = w
        head = []
        for h in headers:
            c = WriteOnlyCell(ws, value=str(h))
            c.data_type = "s"
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1E2A5A")
            head.append(c)
        ws.append(head)
        for r in rows:
            cells = []
            for v in r:
                c = WriteOnlyCell(ws, value=v if isinstance(v, (int, float)) and not isinstance(v, bool)
                                  else ("" if v is None else str(v)))
                if isinstance(c.value, str):
                    c.data_type = "s"
                cells.append(c)
            ws.append(cells)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_rows() -> tuple[list[str], list[list[str]]]:
    return [f[1] for f in FIELDS], SAMPLE_ROWS


def instructions_rows() -> list[list[str]]:
    rows = [[f[1], "Mandatory" if f[2] else "Optional", f[4], ", ".join(f[3][:6])] for f in FIELDS]
    rows += [["", "", "", ""],
             ["Notes", "", "Delete the sample rows before importing. Up to 1000 rows and 5 MB per file. Columns "
              "may have different names - you can map them in the import wizard.", ""],
             ["", "", "Passwords are never collected in this sheet. Each new employee receives a temporary password "
              "that must be changed at first sign-in.", ""],
             ["", "", "Existing employees (same Employee ID or e-mail) are never overwritten automatically - you "
              "choose Skip, Update or Link account for each one.", ""]]
    return rows
