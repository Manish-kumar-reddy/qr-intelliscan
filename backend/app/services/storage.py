"""Durable file storage: local disk as the working copy, Supabase Storage as the permanent copy.

Render's free web service has an ephemeral disk: every restart or redeploy starts with empty upload folders. When
SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are set, every file the app saves is also uploaded to a *private*
Supabase Storage bucket, and a file that is missing on the local disk is downloaded again the first time it is
needed. Both buckets are private: browsers never talk to Supabase, they keep using the app's own /uploads route and
authenticated endpoints, so the existing access rules (pending photos stay private) are unchanged.

Without those settings (local development, tests) the functions below do nothing and the app uses the disk only.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx
from fastapi import HTTPException

from ..config import get_settings

log = logging.getLogger(__name__)
_SAFE = re.compile(r"^[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*\.[a-z0-9]{2,5}$")
_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def enabled() -> bool:
    s = get_settings()
    return bool(s.supabase_url and s.supabase_service_role_key)


def bucket(private: bool) -> str:
    s = get_settings()
    return s.storage_bucket_private if private else s.storage_bucket_public


def local_root(private: bool) -> Path:
    s = get_settings()
    return s.private_upload_path if private else s.upload_path


def _client() -> httpx.Client:          # replaced in tests
    s = get_settings()
    key = s.supabase_service_role_key
    return httpx.Client(base_url=s.supabase_url.rstrip("/") + "/storage/v1", timeout=20,
                        headers={"Authorization": f"Bearer {key}", "apikey": key})


def _check(rel: str) -> None:
    if not rel or ".." in rel or not _SAFE.match(rel):
        raise ValueError(f"unsafe storage path: {rel!r}")


def put(rel: str, data: bytes, *, private: bool) -> None:
    """Upload a file to the permanent store. Raises HTTP 503 if that fails, so the caller does not record a file
    that would disappear at the next restart."""
    if not enabled():
        return
    _check(rel)
    ctype = _TYPES.get(rel.rsplit(".", 1)[-1], "application/octet-stream")
    try:
        with _client() as c:
            r = c.post(f"/object/{bucket(private)}/{rel}", content=data,
                       headers={"Content-Type": ctype, "x-upsert": "true", "Cache-Control": "max-age=31536000"})
        if r.status_code >= 300:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    except Exception as exc:
        log.error("Storage upload failed for %s: %s", rel, exc)
        raise HTTPException(503, "File storage is temporarily unavailable. Please try again in a minute.")


def fetch(rel: str, *, private: bool) -> bytes | None:
    if not enabled():
        return None
    _check(rel)
    try:
        with _client() as c:
            r = c.get(f"/object/{bucket(private)}/{rel}")
    except Exception as exc:
        log.warning("Storage download failed for %s: %s", rel, exc)
        return None
    if r.status_code == 200:
        return r.content
    if r.status_code not in (400, 404):
        log.warning("Storage download for %s returned HTTP %s", rel, r.status_code)
    return None


def ensure_local(rel: str | None, *, private: bool) -> Path | None:
    """The local path of a stored file, downloading it from the permanent store when the disk copy is missing.
    Returns None when the file exists nowhere. Paths outside the upload folder are refused."""
    if not rel:
        return None
    root = local_root(private).resolve()
    p = (root / rel).resolve()
    if root not in p.parents:
        return None
    if p.is_file():
        return p
    try:
        _check(rel)
    except ValueError:
        return None
    data = fetch(rel, private=private)
    if data is None:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(p)
    return p


def remove(rel: str | None, *, private: bool) -> None:
    """Delete the permanent copy (best effort: a failure is logged, never shown to the user)."""
    if not rel or not enabled():
        return
    try:
        _check(rel)
        with _client() as c:
            r = c.request("DELETE", f"/object/{bucket(private)}", json={"prefixes": [rel]})
        if r.status_code >= 300:
            log.warning("Storage delete for %s returned HTTP %s", rel, r.status_code)
    except Exception as exc:
        log.warning("Storage delete failed for %s: %s", rel, exc)


def probe() -> dict | None:
    """Health check: can the server see both buckets? None when the permanent store is not configured."""
    if not enabled():
        return None
    out = {}
    try:
        with _client() as c:
            for private in (False, True):
                r = c.get(f"/bucket/{bucket(private)}")
                out[bucket(private)] = "ok" if r.status_code == 200 else f"HTTP {r.status_code}"
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    return out
