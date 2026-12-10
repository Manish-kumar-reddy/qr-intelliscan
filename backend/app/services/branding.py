"""Company branding images: the logo on light backgrounds, the logo on dark backgrounds and a square icon.

The company profile (company_info row 1) decides which image is used. Each slot holds either
  * "builtin:<file>": an official image bundled with the application in app/assets/brand, or
  * "branding/<random>.png": an image an administrator uploaded (validated and re-encoded, kept in UPLOAD_DIR).
An empty slot means "no logo", and the interface then shows the company name as text.

Every screen, the public QR pages, ID cards (HTML, PNG and the bulk PDF) and the favicon read the image through
one endpoint, /api/public/branding/<slot>.png, so changing the logo once changes it everywhere.
"""
from __future__ import annotations

import hashlib
import io
import re
import secrets
import warnings
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from ..config import get_settings

ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "brand"
SLOTS = {"logo": "logo_path", "logo-dark": "logo_dark_path", "icon": "icon_path"}
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 30_000_000
MIN_SIDE = 32
MAX_SIDE = 2400                       # larger images are scaled down proportionally (never stretched or cropped)
FORMATS = {"PNG", "JPEG", "WEBP"}
_BUILTIN = re.compile(r"^builtin:([a-z0-9-]+\.png)$")
_UPLOADED = re.compile(r"^branding/[0-9a-f]{24}\.png$")


def builtin_files() -> list[str]:
    return sorted(p.name for p in ASSET_DIR.glob("*.png"))


def resolve(ref: str | None) -> Path | None:
    """The file behind a slot value, or None when it is empty, malformed or missing."""
    if not ref:
        return None
    if m := _BUILTIN.match(ref):
        p = ASSET_DIR / m.group(1)
        return p if p.is_file() else None
    if _UPLOADED.match(ref):
        from . import storage
        return storage.ensure_local(ref, private=False)
    return None


def version(ref: str | None) -> str | None:
    """Short content hash, used as a cache-busting query parameter so browsers pick up a new logo at once."""
    p = resolve(ref)
    if not p:
        return None
    st = p.stat()
    return hashlib.sha1(f"{ref}:{st.st_size}:{st.st_mtime_ns}".encode()).hexdigest()[:10]


def url(slot: str, ref: str | None) -> str | None:
    v = version(ref)
    return f"/api/public/branding/{slot}.png?v={v}" if v else None


def clean_logo(raw: bytes) -> bytes:
    """Validated PNG bytes with transparency kept. Raises HTTP 413/422 with a clear message.

    The image is decoded with Pillow (so it must really be PNG, JPEG or WebP whatever its name says) and re-encoded
    from pixels only, which drops metadata and any trailing data. The aspect ratio is always kept."""
    if not raw:
        raise HTTPException(422, "The logo file is empty.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "The logo must be 5 MB or smaller.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(io.BytesIO(raw))
            if probe.format not in FORMATS:
                raise HTTPException(422, "Only PNG, JPG or WebP logos are supported (PNG keeps transparency).")
            if probe.width * probe.height > MAX_PIXELS:
                raise HTTPException(422, "The logo has too many pixels.")
            probe.verify()
            img = Image.open(io.BytesIO(raw))
            img.load()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError):
        raise HTTPException(422, "This file is not a valid PNG, JPG or WebP image.")
    if min(img.size) < MIN_SIDE:
        raise HTTPException(422, f"The logo is too small. Use at least {MIN_SIDE} pixels on each side.")
    img = img.convert("RGBA")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)          # proportional: never distorted
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def save_upload(clean_png: bytes) -> str:
    d = get_settings().upload_path / "branding"
    d.mkdir(parents=True, exist_ok=True)
    rel = f"branding/{secrets.token_hex(12)}.png"
    from . import storage
    storage.put(rel, clean_png, private=False)
    (get_settings().upload_path / rel).write_bytes(clean_png)
    return rel


def delete_upload(ref: str | None) -> None:
    """Delete an uploaded logo file. Bundled images are never deleted."""
    if ref and _UPLOADED.match(ref):
        from . import storage
        root = get_settings().upload_path.resolve()
        p = (root / ref).resolve()
        if root in p.parents:
            p.unlink(missing_ok=True)
            storage.remove(ref, private=False)


@lru_cache(maxsize=16)
def _load(path: str, mtime: int) -> Image.Image:
    return Image.open(path).convert("RGBA")


def image(ref: str | None) -> Image.Image | None:
    """The logo as a Pillow image (for server-rendered ID cards), or None."""
    p = resolve(ref)
    if not p:
        return None
    try:
        return _load(str(p), p.stat().st_mtime_ns).copy()
    except OSError:
        return None


WEB_HEIGHT = 160        # the largest on-screen logo is 48 px tall; 160 px stays sharp on 3x phone screens


@lru_cache(maxsize=16)
def _web_png(path: str, mtime: int, square: bool) -> bytes:
    img = Image.open(path).convert("RGBA")
    limit = (256, 256) if square else (WEB_HEIGHT * 8, WEB_HEIGHT)
    if img.width > limit[0] or img.height > limit[1]:
        img.thumbnail(limit, Image.LANCZOS)                       # proportional, never distorted
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def web_image(ref: str | None, *, square: bool = False) -> bytes | None:
    """A screen-sized copy of the logo for browsers (the original is kept for ID cards and print). Cached per file."""
    p = resolve(ref)
    if not p:
        return None
    try:
        return _web_png(str(p), p.stat().st_mtime_ns, square)
    except OSError:
        return None
