"""Read-only Google Sheets access through a service account (no public sharing, no stored user tokens).

Setup (see README): create a service account in Google Cloud, enable the Google Sheets API (and the Google Drive API
for Form photo uploads), download its JSON key OUTSIDE the project folder, set GOOGLE_SERVICE_ACCOUNT_FILE in
backend/.env, then share each employee sheet with the service account's e-mail as *Viewer*.

Scopes are read-only: spreadsheets.readonly and drive.readonly. Nothing is written to Google.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from . import monitoring, retry

from ..config import get_settings

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly", "https://www.googleapis.com/auth/drive.readonly"]
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3/files"
SHEET_ID = re.compile(r"/spreadsheets/d/([a-zA-Z0-9_-]{20,})")
BARE_ID = re.compile(r"^[a-zA-Z0-9_-]{30,}$")


class SheetsError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


DEFAULT_KEY = Path("~/.config/qr-intelliscan/service-account.json")
PROJECT_DIR = Path(__file__).resolve().parents[3]


def _key_file() -> Path | None:
    p = get_settings().google_service_account_file
    if p is None:                                         # not set at all: use the default location if present
        d = DEFAULT_KEY.expanduser()
        return d if d.is_file() else None
    p = p.strip()
    return Path(p).expanduser() if p else None


def _shown(p: Path) -> str:
    """Path for display: home folder as ~ (never the file's contents)."""
    try:
        return "~/" + str(p.resolve().relative_to(Path.home().resolve()))
    except ValueError:
        return str(p)


def _key_warnings(p: Path) -> list[str]:
    w = []
    try:
        if PROJECT_DIR in p.resolve().parents:
            w.append("The key file is inside the project folder - move it to ~/.config/qr-intelliscan/ so it can "
                     "never end up in a ZIP or in Git.")
        if p.stat().st_mode & 0o077:
            w.append(f"The key file can be read by other users - run: chmod 600 {_shown(p)}")
    except OSError:
        pass
    return w


def status() -> dict:
    """Never returns the key - only whether it is usable and which e-mail to share sheets with."""
    p = _key_file()
    if not p:
        return {"configured": False, "service_account_email": None, "key_file": None, "warnings": [],
                "hint": "Save the service-account JSON key as ~/.config/qr-intelliscan/service-account.json (or set "
                        "GOOGLE_SERVICE_ACCOUNT_FILE in backend/.env) and restart the backend."}
    if not p.is_file():
        return {"configured": False, "service_account_email": None, "key_file": _shown(p), "warnings": [],
                "hint": f"GOOGLE_SERVICE_ACCOUNT_FILE points to {_shown(p)}, which does not exist."}
    try:
        info = json.loads(p.read_text())
    except (OSError, ValueError):
        return {"configured": False, "service_account_email": None, "key_file": _shown(p), "warnings": [],
                "hint": "The service-account key is not valid JSON."}
    if info.get("type") != "service_account" or not info.get("client_email") or not info.get("private_key"):
        return {"configured": False, "service_account_email": None, "key_file": _shown(p), "warnings": [],
                "hint": "The key file is not a Google service-account key (type must be service_account). Download "
                        "it from IAM & Admin → Service accounts → Keys → Add key → JSON."}
    return {"configured": True, "service_account_email": info["client_email"], "project_id": info.get("project_id"),
            "key_file": _shown(p), "warnings": _key_warnings(p), "hint": None}


_token = {"value": None, "exp": 0.0}
_lock = threading.Lock()


def _access_token() -> str:
    st = status()
    if not st["configured"]:
        raise SheetsError("Google Sheets is not connected. " + st["hint"] + " CSV and Excel upload still work.", 503)
    with _lock:
        if _token["value"] and time.time() < _token["exp"] - 120:
            return _token["value"]
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        try:
            creds = service_account.Credentials.from_service_account_file(str(_key_file()), scopes=SCOPES)
            creds.refresh(Request())
        except Exception as exc:                          # bad key, revoked key, network
            text = str(exc).lower()
            if "invalid_grant" in text or "invalid jwt" in text or "account not found" in text:
                raise SheetsError("Google rejected the service-account key (invalid_grant): it was deleted or "
                                  "disabled, or the file is not the one Google gave you. Create a new JSON key under "
                                  "IAM & Admin → Service accounts → Keys and replace the file.", 502) from None
            if "connection" in text or "timed out" in text or "name resolution" in text:
                raise SheetsError("Cannot reach Google to sign in the service account. Check the internet "
                                  "connection.", 503) from None
            raise SheetsError(f"Google rejected the service-account credentials ({type(exc).__name__}). Check the "
                              "key file.", 502) from None
        _token["value"] = creds.token
        _token["exp"] = creds.expiry.timestamp() if creds.expiry else time.time() + 3000
        return creds.token


def spreadsheet_id(url: str) -> str:
    url = (url or "").strip()
    m = SHEET_ID.search(url)
    if m:
        return m.group(1)
    if BARE_ID.match(url):
        return url
    raise SheetsError("Paste the full Google Sheets link (https://docs.google.com/spreadsheets/d/...).", 422)


class _Transient(Exception):
    def __init__(self, response):
        super().__init__(f"HTTP {response.status_code}")
        self.response = response


def _get(url: str, params: dict | None = None, *, binary: bool = False, max_bytes: int = 10 * 1024 * 1024):
    token = _access_token()

    def once():
        with httpx.Client(timeout=httpx.Timeout(30, connect=10)) as c:
            resp = c.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        if resp.status_code == 429 or resp.status_code >= 500:
            raise _Transient(resp)
        return resp

    # A GET only reads, so a temporary failure (timeout, network, 429, 5xx) is retried: 3 attempts in total with
    # exponential backoff. Anything else (no access, not found) is returned at once.
    try:
        r, used = retry.call(once, attempts=3, base=0.6,
                             retry_if=lambda e: isinstance(e, (_Transient, httpx.TimeoutException, httpx.TransportError)))
        if used > 1:
            monitoring.record_recovery("integration_retry", "google", "recovered", attempts=used,
                                       detail=f"Google Sheets read succeeded after {used} attempts.")
    except retry.RetryExhausted as exc:
        last = exc.last
        if isinstance(last, _Transient):
            r = last.response                        # fall through to the HTTP status handling below
        else:
            err = SheetsError("Google Sheets timed out. Try again.", 504) if isinstance(last, httpx.TimeoutException) \
                else SheetsError("Cannot reach Google. Check the internet connection.", 503)
            monitoring.record_recovery("integration_retry", "google", "gave_up", attempts=exc.attempts,
                                       detail=err.message)
            raise err from None
        monitoring.record_recovery("integration_retry", "google", "gave_up", attempts=exc.attempts,
                                   detail=f"Google Sheets kept answering HTTP {r.status_code}.")
    if r.status_code in (401, 403):
        email = status()["service_account_email"]
        try:
            err = r.json().get("error", {})
        except ValueError:
            err = {}
        text = json.dumps(err)
        if "SERVICE_DISABLED" in text or "has not been used in project" in text or "is disabled" in text:
            api = "Google Drive API" if "drive" in url else "Google Sheets API"
            lib = "drive.googleapis.com" if "drive" in url else "sheets.googleapis.com"
            proj = status().get("project_id") or ""
            raise SheetsError(f"The {api} is not enabled for your Google Cloud project. Enable it at "
                              f"https://console.cloud.google.com/apis/library/{lib}"
                              f"{'?project=' + proj if proj else ''} , wait a minute, then try again.", 403)
        raise SheetsError(f"No access. Share the sheet with {email} as Viewer (it does not need to be public), "
                          "and make sure the Google Sheets API is enabled for the project.", 403)
    if r.status_code == 404:
        raise SheetsError("Spreadsheet or worksheet not found. Check the link.", 404)
    if r.status_code == 429:
        raise SheetsError("Google Sheets rate limit reached. Wait a minute and try again.", 429)
    if r.status_code >= 400:
        raise SheetsError(f"Google Sheets returned HTTP {r.status_code}.", 502)
    if binary:
        if len(r.content) > max_bytes:
            raise SheetsError("File too large.", 413)
        return r.content
    return r.json()


def worksheets(url: str) -> dict:
    sid = spreadsheet_id(url)
    meta = _get(f"{SHEETS}/{sid}", {"fields": "properties.title,sheets.properties(title,sheetId,gridProperties)"})
    sheets = [{"title": s["properties"]["title"],
               "rows": s["properties"].get("gridProperties", {}).get("rowCount")} for s in meta.get("sheets", [])]
    return {"spreadsheet_id": sid, "title": meta.get("properties", {}).get("title", "Google Sheet"), "sheets": sheets}


def values(url: str, sheet: str) -> list[list[str]]:
    sid = spreadsheet_id(url)
    data = _get(f"{SHEETS}/{sid}/values/{quote(sheet, safe='')}",
                {"valueRenderOption": "FORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING",
                 "majorDimension": "ROWS"})
    return data.get("values", [])


def drive_file(link: str) -> bytes:
    """Photo uploaded through a Google Form (stored in the form owner's Drive, shared with the service account)."""
    m = re.search(r"(?:id=|/d/)([\w-]{20,})", link or "")
    if not m:
        raise SheetsError("Not a Google Drive link.", 422)
    return _get(f"{DRIVE}/{m.group(1)}", {"alt": "media", "supportsAllDrives": "true"}, binary=True,
                max_bytes=5 * 1024 * 1024)


def test_connection(url: str | None = None) -> dict:
    """Real check: obtain an access token from Google and, if a sheet link is given, read its worksheets and the
    first rows. Returns what worked; raises SheetsError with an actionable message for what did not."""
    st = status()
    out = {"configured": st["configured"], "service_account_email": st["service_account_email"],
           "project_id": st.get("project_id"), "warnings": st.get("warnings", []), "token": False, "sheet": None}
    with _lock:
        _token.update(value=None, exp=0.0)                    # force a fresh token: proves the key really works
    _access_token()
    out["token"] = True
    if url:
        meta = worksheets(url)
        first = meta["sheets"][0]["title"] if meta["sheets"] else None
        rows = values(url, first) if first else []
        out["sheet"] = {"title": meta["title"], "worksheets": [s["title"] for s in meta["sheets"]],
                        "first_worksheet": first, "header": rows[0] if rows else [],
                        "data_rows": max(0, len(rows) - 1)}
    return out
