"""Company information: serialisation and AI change-set application."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import CompanyInfo, Employee
from ..utils import iso_utc
from . import branding

TEXT_FIELDS = ("name", "legal_name", "tagline", "description", "mission", "vision", "website", "contact_email",
               "contact_phone", "headquarters", "careers_url")
LIST_FIELDS = ("branches", "services", "hiring", "products", "social_links")
IMAGE_FIELDS = ("logo_path", "logo_dark_path", "icon_path")
# Sections of the public QR profile an administrator can hide. Empty sections are always hidden.
SECTIONS = {
    "overview": "Overview (description)", "mission_vision": "Mission & vision", "services": "Services",
    "products": "Products", "locations": "Locations & directions", "contact": "Official contact",
    "careers": "Careers & openings", "social": "Social links",
}
PROFILE_FILE = Path(__file__).resolve().parent.parent / "assets" / "brand" / "company_profile.json"

# Addresses that are obviously not real (www.example.com, hello@example.com, *.test, localhost, ...).
_PLACEHOLDER_HOST = re.compile(r"(^|\.)(example\.(com|org|net)|example|localhost|test|invalid|local)$", re.I)
# Free personal mailbox providers. Such an address is private unless an administrator approves it for display.
PERSONAL_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com", "rocketmail.com",
    "outlook.com", "outlook.in", "hotmail.com", "hotmail.co.in", "live.com", "live.in", "msn.com", "icloud.com",
    "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "zohomail.com", "zohomail.in",
    "yandex.com", "yandex.ru", "gmx.com", "gmx.net", "mail.com", "rediffmail.com", "tutanota.com", "fastmail.com",
}
_MAPS_HOSTS = ("www.google.com", "google.com", "maps.google.com", "maps.app.goo.gl", "goo.gl")


def _host(value: str | None) -> str:
    v = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (value or "").strip(), flags=re.I)
    return v.split("/")[0].split("?")[0].split(":")[0].lower()


def is_placeholder_url(url: str | None) -> bool:
    h = _host(url)
    return not h or "." not in h or bool(_PLACEHOLDER_HOST.search(h))


def is_web_url(url: str | None) -> bool:
    """A real http(s) link (never javascript:, data: or a placeholder such as www.example.com)."""
    return bool(url) and bool(re.match(r"^https?://[^\s<>\"']+$", url.strip(), re.I)) and not is_placeholder_url(url)


def email_domain(email: str | None) -> str:
    return (email or "").strip().rsplit("@", 1)[-1].lower() if "@" in (email or "") else ""


def is_placeholder_email(email: str | None) -> bool:
    d = email_domain(email)
    return not d or "." not in d or bool(_PLACEHOLDER_HOST.search(d))


def is_personal_email(email: str | None) -> bool:
    return email_domain(email) in PERSONAL_EMAIL_DOMAINS


def public_email(e: Employee) -> str | None:
    """The professional e-mail shown on the public profile, if any.

    Hidden when the administrator turned it off, when it is a placeholder (name@example.com) and when it is a personal
    mailbox (gmail.com, outlook.com, ...) that an administrator has not explicitly approved for public display."""
    email = (e.work_email or "").strip()
    if not email or not e.show_email_public or is_placeholder_email(email):
        return None
    if is_personal_email(email) and not e.personal_email_public:
        return None
    return email


def is_verified(e: Employee) -> bool:
    """Only active employees whose login (if any) is also active are shown as verified."""
    return bool(e.is_active) and (e.user is None or bool(e.user.is_active))


def directions_url(branch: dict) -> str | None:
    """Google Maps directions link (a plain link: no API key, no embedded map, nothing loaded until tapped)."""
    m = (branch.get("maps_url") or "").strip()
    if is_web_url(m) and _host(m) in _MAPS_HOSTS and m.lower().startswith("https://"):
        return m
    addr = " ".join(x for x in ((branch.get("address") or "").strip(), (branch.get("city") or "").strip()) if x)
    return f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(addr)}" if addr else None


def load_profile_file(path: Path | None = None) -> dict:
    """Company profile JSON (keys starting with '_' are notes such as sources and are ignored)."""
    data = json.loads((path or PROFILE_FILE).read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _blank_company() -> CompanyInfo:
    return CompanyInfo(id=1, name="Your Company", branches=[], services=[], hiring=[], products=[], social_links=[])


def get_company(db: Session) -> CompanyInfo:
    """The single company profile. A new database starts from the bundled verified profile, if present."""
    c = db.get(CompanyInfo, 1)
    if not c:
        c = _blank_company()
        if PROFILE_FILE.is_file():
            try:
                persist(c, {**company_state(c), **load_profile_file()}, images=True)
            except (OSError, ValueError):
                c = _blank_company()
        db.add(c)
        db.flush()
    return c


def registered_headcount(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Employee).where(Employee.is_active.is_(True))) or 0


def sections(c_or_state) -> dict:
    raw = (c_or_state.get("public_sections") if isinstance(c_or_state, dict) else c_or_state.public_sections) or {}
    return {k: bool(raw.get(k, True)) for k in SECTIONS}


def company_state(c: CompanyInfo) -> dict:
    """Editable fields only (what persist() writes)."""
    out = {f: getattr(c, f) for f in TEXT_FIELDS}
    out.update({f: list(getattr(c, f) or []) for f in LIST_FIELDS})
    out.update({f: getattr(c, f) for f in IMAGE_FIELDS})
    out["reported_headcount"] = c.reported_headcount
    out["show_headcount_public"] = bool(c.show_headcount_public)
    out["public_sections"] = sections(c)
    return out


def company_dict(db: Session, c: CompanyInfo | None = None) -> dict:
    """Full company profile for signed-in users (administrators edit it)."""
    c = c or get_company(db)
    registered = registered_headcount(db)
    out = company_state(c)
    out.update({
        "registered_headcount": registered,
        "total_headcount": max(c.reported_headcount or 0, registered),
        "open_positions": sum(int(h.get("openings") or 0) for h in (c.hiring or [])),
        "updated_at": iso_utc(c.updated_at),
        "logo_url": branding.url("logo", c.logo_path),
        "logo_dark_url": branding.url("logo-dark", c.logo_dark_path),
        "icon_url": branding.url("icon", c.icon_path),
        "section_labels": SECTIONS,
    })
    return out


def branding_dict(c: CompanyInfo) -> dict:
    """What every screen needs to show the company brand (public, tiny, cacheable)."""
    return {"name": c.name, "legal_name": c.legal_name, "tagline": c.tagline,
            "website": c.website if is_web_url(c.website) else None,
            "logo_url": branding.url("logo", c.logo_path), "logo_dark_url": branding.url("logo-dark", c.logo_dark_path),
            "icon_url": branding.url("icon", c.icon_path)}


def public_company(state: dict) -> dict:
    """The company as anyone scanning a QR code sees it: approved sections only, no empty or placeholder values.

    Works on a company_dict() or on an unsaved draft, so the admin preview shows exactly what will be published."""
    show = sections(state)
    text = lambda k: (state.get(k) or "").strip() or None  # noqa: E731
    out: dict = {"name": text("name") or "Company", "legal_name": text("legal_name"), "tagline": text("tagline"),
                 "logo_url": state.get("logo_url"), "logo_dark_url": state.get("logo_dark_url"),
                 "icon_url": state.get("icon_url"), "updated_at": state.get("updated_at")}
    website = text("website")
    out["website"] = website if is_web_url(website) else None
    if show["overview"]:
        out["description"] = text("description")
    if show["mission_vision"]:
        out["mission"], out["vision"] = text("mission"), text("vision")
    if show["services"]:
        out["services"] = [s.strip() for s in state.get("services") or [] if isinstance(s, str) and s.strip()]
    if show["products"]:
        out["products"] = [{"name": p["name"].strip(), "description": (p.get("description") or "").strip() or None,
                            "url": p.get("url") if is_web_url(p.get("url")) else None}
                           for p in state.get("products") or [] if isinstance(p, dict) and (p.get("name") or "").strip()]
    if show["locations"]:
        locs = []
        for b in state.get("branches") or []:
            if not isinstance(b, dict) or not ((b.get("city") or "").strip() or (b.get("address") or "").strip()):
                continue
            locs.append({"city": (b.get("city") or "").strip(), "label": (b.get("label") or "").strip() or None,
                         "address": (b.get("address") or "").strip() or None, "directions_url": directions_url(b)})
        out["locations"] = locs
        hq = text("headquarters")
        if hq and not any(hq == l["address"] for l in locs):
            out["locations"].insert(0, {"city": "", "label": "Headquarters", "address": hq,
                                        "directions_url": directions_url({"address": hq})})
    if show["contact"]:
        email, phone = text("contact_email"), text("contact_phone")
        out["contact_email"] = email if email and not is_placeholder_email(email) else None
        out["contact_phone"] = phone if phone and len(re.sub(r"\D", "", phone)) >= 6 else None
    if show["careers"]:
        careers = text("careers_url")
        out["careers_url"] = careers if is_web_url(careers) else None
        out["hiring"] = [{"role": h["role"].strip(), "openings": h.get("openings") or None,
                          "notes": (h.get("notes") or "").strip() or None}
                         for h in state.get("hiring") or [] if isinstance(h, dict) and (h.get("role") or "").strip()]
    if show["social"]:
        out["social_links"] = [{"platform": s["platform"].strip(), "url": s["url"].strip()}
                               for s in state.get("social_links") or []
                               if isinstance(s, dict) and (s.get("platform") or "").strip() and is_web_url(s.get("url"))]
    if state.get("show_headcount_public"):
        out["employee_count"] = state.get("total_headcount")
    return {k: v for k, v in out.items() if v not in (None, "", [])}


# --------------------------------------------------------------------------- AI change sets
class CompanyOperation(BaseModel):
    op: Literal[
        "set_field", "adjust_reported_headcount", "set_reported_headcount",
        "add_branch", "remove_branch", "add_service", "remove_service",
        "add_hiring", "remove_hiring",
    ]
    field: Literal["name", "legal_name", "tagline", "description", "mission", "vision", "website",
                   "contact_email", "contact_phone", "headquarters", "careers_url"] | None = None
    value: str | None = Field(None, max_length=2000, description="New text value / service name")
    number: int | None = Field(None, ge=-100000, le=1000000,
                               description="Headcount delta or absolute value, or number of openings")
    city: str | None = Field(None, max_length=120)
    address: str | None = Field(None, max_length=300)
    role: str | None = Field(None, max_length=120, description="Job role for hiring operations")
    notes: str | None = Field(None, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, data):
        """Small local models often use synonyms for field names; normalise them."""
        if not isinstance(data, dict):
            return data
        d = dict(data)
        for alias in ("openings", "count", "delta", "amount", "quantity", "headcount", "positions"):
            if d.get("number") in (None, "") and d.get(alias) not in (None, ""):
                d["number"] = d[alias]
        if isinstance(d.get("number"), str):
            digits = "".join(ch for ch in d["number"] if ch.isdigit() or ch == "-")
            d["number"] = int(digits) if digits.strip("-") else None
        for alias in ("service", "name", "text"):
            if not d.get("value") and d.get(alias) and d.get("op") in ("add_service", "remove_service"):
                d["value"] = d[alias]
        for alias in ("branch", "location", "name"):
            if not d.get("city") and d.get(alias) and d.get("op") in ("add_branch", "remove_branch"):
                d["city"] = d[alias]
        for alias in ("position", "title", "job", "value"):
            if not d.get("role") and d.get(alias) and d.get("op") in ("add_hiring", "remove_hiring"):
                d["role"] = d[alias]
        return {k: v for k, v in d.items() if k in cls.model_fields}


class CompanyUpdatePlan(BaseModel):
    """Validated list of operations (stored in proposals, editable by admins)."""
    summary: str = Field(..., max_length=400)
    operations: list[CompanyOperation] = Field(..., min_length=1, max_length=20)


def validate_plan(plan: CompanyUpdatePlan) -> None:
    for i, op in enumerate(plan.operations):
        need = {
            "set_field": ["field", "value"], "adjust_reported_headcount": ["number"],
            "set_reported_headcount": ["number"], "add_branch": ["city"], "remove_branch": ["city"],
            "add_service": ["value"], "remove_service": ["value"], "add_hiring": ["role", "number"],
            "remove_hiring": ["role"],
        }[op.op]
        missing = [f for f in need if getattr(op, f) in (None, "")]
        if missing:
            raise ValueError(f"operations[{i}] ({op.op}) is missing required fields: {', '.join(missing)}")
        if op.op == "add_hiring" and (op.number or 0) <= 0:
            raise ValueError(f"operations[{i}] add_hiring needs a positive 'number' of openings")


def _clean(v):
    return None if v is None or str(v).strip().lower() in ("", "null", "none", "n/a") else str(v).strip()


class AIHiring(BaseModel):
    role: str = Field(..., min_length=2, max_length=120, description="Singular job title, e.g. 'Python Developer'")
    openings: int = Field(..., ge=1, le=10000, description="Number of open positions")


class AIBranch(BaseModel):
    city: str = Field(..., min_length=2, max_length=120)
    address: str = Field("", max_length=300)


class AIFieldUpdate(BaseModel):
    field: Literal["name", "legal_name", "tagline", "description", "mission", "vision", "website", "contact_email",
                   "contact_phone", "headquarters", "careers_url"]
    value: str = Field(..., min_length=1, max_length=2000)


class AICompanyChanges(BaseModel):
    """Schema the model fills in. Typed lists with required fields work well with small local models."""
    summary: str = Field(..., max_length=400, description="One sentence describing the change")
    headcount_change: int = Field(0, ge=-100000, le=100000,
                                  description="Only when people actually joined (+N) or left (-N) the company. "
                                              "0 for hiring/open positions.")
    new_total_headcount: int | None = Field(None, ge=0, description="Only if an absolute total is stated")
    add_branches: list[AIBranch] = Field(default_factory=list)
    remove_branches: list[str] = Field(default_factory=list)
    add_services: list[str] = Field(default_factory=list)
    remove_services: list[str] = Field(default_factory=list)
    add_hiring: list[AIHiring] = Field(default_factory=list)
    close_hiring: list[str] = Field(default_factory=list, description="Roles no longer being hired")
    field_updates: list[AIFieldUpdate] = Field(default_factory=list)

    def to_plan(self) -> CompanyUpdatePlan:
        ops: list[dict] = []
        if self.new_total_headcount is not None:
            ops.append({"op": "set_reported_headcount", "number": self.new_total_headcount})
        elif self.headcount_change:
            ops.append({"op": "adjust_reported_headcount", "number": self.headcount_change})
        ops += [{"op": "add_branch", "city": b.city, "address": _clean(b.address)} for b in self.add_branches
                if _clean(b.city)]
        ops += [{"op": "remove_branch", "city": c} for c in map(_clean, self.remove_branches) if c]
        ops += [{"op": "add_service", "value": v} for v in map(_clean, self.add_services) if v]
        ops += [{"op": "remove_service", "value": v} for v in map(_clean, self.remove_services) if v]
        ops += [{"op": "add_hiring", "role": h.role, "number": h.openings} for h in self.add_hiring if _clean(h.role)]
        ops += [{"op": "remove_hiring", "role": r} for r in map(_clean, self.close_hiring) if r]
        ops += [{"op": "set_field", "field": f.field, "value": f.value} for f in self.field_updates]
        if not ops:
            raise ValueError("No changes were identified. Every list is empty and headcount_change is 0; "
                             "fill in the fields that the instruction asks to change.")
        ops = [{k: v for k, v in o.items() if v is not None} for o in ops]
        return CompanyUpdatePlan(summary=self.summary, operations=ops)


_HEADCOUNT_WORDS = re.compile(r"join|left|leav|resign|onboard|laid off|retire|headcount|total|strength", re.I)


def ai_changes_validator(instruction: str):
    """Semantic checks fed back to the model on failure (one corrective retry)."""
    def check(c: AICompanyChanges) -> None:
        if c.add_hiring and c.headcount_change and not _HEADCOUNT_WORDS.search(instruction):
            raise ValueError("headcount_change must be 0: the instruction only mentions hiring/open positions, "
                             "and open positions are not employees yet.")
        validate_plan(c.to_plan())
    return check


def apply_operations(state: dict, operations: list[dict]) -> tuple[dict, list[str], list[str]]:
    """Apply operations to a company dict. Returns (new_state, change descriptions, warnings)."""
    s = copy.deepcopy(state)
    changes, warnings = [], []
    for raw in operations:
        op = CompanyOperation.model_validate(raw)
        if op.op == "set_field":
            s[op.field] = op.value
            changes.append(f"Set {op.field.replace('_', ' ')} to “{op.value}”")
        elif op.op == "adjust_reported_headcount":
            base = s.get("reported_headcount")
            if base is None:
                base = s["registered_headcount"]
            s["reported_headcount"] = max(0, base + op.number)
            changes.append(f"Reported headcount {base} → {s['reported_headcount']} ({op.number:+d})")
            warnings.append(
                f"Only {s['registered_headcount']} employees are registered in the system. Add employee records "
                "to issue QR IDs; reported headcount is tracked separately.")
        elif op.op == "set_reported_headcount":
            s["reported_headcount"] = max(0, op.number)
            changes.append(f"Reported headcount set to {op.number}")
        elif op.op == "add_branch":
            if any(b.get("city", "").lower() == op.city.lower() for b in s["branches"]):
                warnings.append(f"A branch in {op.city} already exists; it will be updated.")
                s["branches"] = [b for b in s["branches"] if b.get("city", "").lower() != op.city.lower()]
            s["branches"].append({"city": op.city, "address": op.address or ""})
            changes.append(f"Add branch: {op.city}")
        elif op.op == "remove_branch":
            before = len(s["branches"])
            s["branches"] = [b for b in s["branches"] if b.get("city", "").lower() != op.city.lower()]
            if len(s["branches"]) == before:
                warnings.append(f"No branch named {op.city} was found.")
            else:
                changes.append(f"Remove branch: {op.city}")
        elif op.op == "add_service":
            if op.value.lower() in (x.lower() for x in s["services"]):
                warnings.append(f"Service “{op.value}” already listed.")
            else:
                s["services"].append(op.value)
                changes.append(f"Add service: {op.value}")
        elif op.op == "remove_service":
            before = len(s["services"])
            s["services"] = [x for x in s["services"] if x.lower() != op.value.lower()]
            changes.append(f"Remove service: {op.value}") if len(s["services"]) < before else \
                warnings.append(f"Service “{op.value}” was not found.")
        elif op.op == "add_hiring":
            existing = next((h for h in s["hiring"] if h.get("role", "").lower() == op.role.lower()), None)
            if existing:
                existing["openings"] = int(existing.get("openings") or 0) + op.number
                if op.notes:
                    existing["notes"] = op.notes
                changes.append(f"Hiring: {op.role} openings → {existing['openings']}")
            else:
                s["hiring"].append({"role": op.role, "openings": op.number, "notes": op.notes or ""})
                changes.append(f"Hiring: {op.number} × {op.role}")
        elif op.op == "remove_hiring":
            before = len(s["hiring"])
            s["hiring"] = [h for h in s["hiring"] if h.get("role", "").lower() != op.role.lower()]
            changes.append(f"Close hiring: {op.role}") if len(s["hiring"]) < before else \
                warnings.append(f"No open role “{op.role}” found.")
    s["open_positions"] = sum(int(h.get("openings") or 0) for h in s["hiring"])
    s["total_headcount"] = max(s.get("reported_headcount") or 0, s["registered_headcount"])
    return s, changes, warnings


def persist(c: CompanyInfo, state: dict, *, images: bool = False) -> None:
    """Write the editable fields of a state dict. Branding images change only when images=True (logo endpoints and
    the verified-profile command), so a text edit can never clear a logo by accident."""
    for f in TEXT_FIELDS:
        if f in state:
            v = state.get(f)
            setattr(c, f, v.strip() if isinstance(v, str) and v.strip() else None)
    c.reported_headcount = state.get("reported_headcount")
    for f in LIST_FIELDS:
        if f in state:
            setattr(c, f, list(state.get(f) or []))
    if "show_headcount_public" in state:
        c.show_headcount_public = bool(state["show_headcount_public"])
    if "public_sections" in state:
        c.public_sections = {k: bool((state["public_sections"] or {}).get(k, True)) for k in SECTIONS}
    if images:
        for f in IMAGE_FIELDS:
            if f in state:
                setattr(c, f, state[f] or None)


def company_prompt(state: dict, instruction: str) -> str:
    view = {k: state.get(k) for k in (*TEXT_FIELDS, "reported_headcount", "registered_headcount",
                                      "branches", "services", "hiring")}
    return (
        "Convert the administrator's instruction into a structured change set for the company profile.\n"
        "Rules: only fill in what the instruction asks to change; leave everything else empty / 0. "
        "Convert number words to digits (ten -> 10). Job roles are singular Title Case ('Python Developer'). "
        "Service names are Title Case. 'N new employees joined' means headcount_change = N. "
        "Hiring or open positions are NOT employees yet: they never change headcount_change.\n"
        f"Current company profile: {view}\n"
        f"Administrator instruction: <<<{instruction}>>>"
    )
