"""Settings for automatic onboarding: ID formats, credential method and delivery (stored in app_settings)."""
from __future__ import annotations

import copy
import re
from typing import Any

from sqlalchemy.orm import Session

from ..utils import get_setting, set_setting

KEY = "onboarding_delivery"
PREFIX_RE = re.compile(r"^[A-Z][A-Z0-9-]{0,15}$")

DEFAULTS: dict[str, Any] = {
    # Sequential IDs for approved people. The ID is also the username (login is not case-sensitive).
    "id_formats": {
        "employee": {"prefix": "AISEMP", "start": 1001, "digits": 4},
        "student": {"prefix": "AISSTU", "start": 1001, "digits": 4},
    },
    "username_from_id": True,
    # activation: the person chooses a password through a single-use link (no password is ever sent).
    # temporary_password: the previous behaviour - a one-time password shown to the administrator.
    "credential_method": "activation",
    "activation_hours": 72,
    # Send the welcome e-mail with the ID card automatically right after approval.
    "auto_email": True,
}


def get(db: Session) -> dict:
    stored = get_setting(db, KEY) or {}
    out = copy.deepcopy(DEFAULTS)
    for k, v in stored.items():
        if k == "id_formats" and isinstance(v, dict):
            for aud, fmt in v.items():
                if aud in out["id_formats"] and isinstance(fmt, dict):
                    out["id_formats"][aud].update({x: fmt[x] for x in ("prefix", "start", "digits") if x in fmt})
        elif k in out:
            out[k] = v
    return out


def validate(new: dict) -> dict:
    """Clean a settings update; raises ValueError with a readable message."""
    out: dict[str, Any] = {}
    if "id_formats" in new:
        fmts = {}
        for aud in ("employee", "student"):
            fmt = (new["id_formats"] or {}).get(aud)
            if fmt is None:
                continue
            prefix = str(fmt.get("prefix", "")).strip().upper()
            if not PREFIX_RE.match(prefix):
                raise ValueError(f"The {aud} ID prefix must start with a letter and use only letters, digits or "
                                 "'-' (up to 16 characters).")
            try:
                start, digits = int(fmt.get("start", 1001)), int(fmt.get("digits", 4))
            except (TypeError, ValueError):
                raise ValueError("Start number and digits must be whole numbers.")
            if not 1 <= start <= 99_999_999:
                raise ValueError("The starting number must be between 1 and 99,999,999.")
            if not 3 <= digits <= 8:
                raise ValueError("Digits must be between 3 and 8.")
            fmts[aud] = {"prefix": prefix, "start": start, "digits": digits}
        if fmts.get("employee") and fmts.get("student") and fmts["employee"]["prefix"] == fmts["student"]["prefix"]:
            raise ValueError("Employees and students need different ID prefixes.")
        out["id_formats"] = fmts
    if "credential_method" in new:
        if new["credential_method"] not in ("activation", "temporary_password"):
            raise ValueError("Unknown credential method.")
        out["credential_method"] = new["credential_method"]
    if "activation_hours" in new:
        try:
            h = int(new["activation_hours"])
        except (TypeError, ValueError):
            raise ValueError("Activation validity must be a whole number of hours.")
        if not 1 <= h <= 24 * 14:
            raise ValueError("Activation links can be valid for 1 hour to 14 days.")
        out["activation_hours"] = h
    for k in ("auto_email", "username_from_id"):
        if k in new:
            out[k] = bool(new[k])
    return out


def save(db: Session, changes: dict) -> dict:
    current = dict(get_setting(db, KEY) or {})
    merged = {**current, **changes}
    if "id_formats" in changes:
        merged["id_formats"] = {**(current.get("id_formats") or {}), **changes["id_formats"]}
    set_setting(db, KEY, merged)
    return get(db)
