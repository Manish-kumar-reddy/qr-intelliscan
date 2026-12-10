"""Support-ticket screenshots: real-image validation, metadata removal, private storage.

The bytes must decode as a PNG, JPEG or WebP image (the file name and content type are ignored). The image is
re-encoded from pixels only, so EXIF (GPS, device), XMP, ICC and text chunks are dropped. Files live in
PRIVATE_UPLOAD_DIR/support/, which is never served publicly; they are read only through ticket permission checks.
"""
from __future__ import annotations

import io
import re
import secrets
import warnings
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import get_settings

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_SIDE = 2560                     # larger screenshots are scaled down (text stays readable)
MAX_PER_TICKET = 10
FORMATS = {"PNG", "JPEG", "WEBP"}
_NAME = re.compile(r"^support/[0-9a-f]{32}\.(png|jpg)$")


def clean(raw: bytes) -> tuple[bytes, str, int, int]:
    """(bytes, extension, width, height) of a validated, metadata-free image."""
    if not raw:
        raise HTTPException(422, "The screenshot is empty.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Screenshots must be 5 MB or smaller.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(io.BytesIO(raw))
            fmt = probe.format
            if fmt not in FORMATS:
                raise HTTPException(422, "Only PNG, JPG or WebP screenshots are supported.")
            if probe.width * probe.height > MAX_PIXELS:
                raise HTTPException(422, "The image has too many pixels.")
            probe.verify()
            img = Image.open(io.BytesIO(raw))
            img.load()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError):
        raise HTTPException(422, "This file is not a valid PNG, JPG or WebP image.")
    img = ImageOps.exif_transpose(img)
    if min(img.size) < 16:
        raise HTTPException(422, "The image is too small to be a screenshot.")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if fmt == "PNG" or img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA") if img.mode in ("LA", "P") else img
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        img.save(out, format="PNG", optimize=True)            # pixels only: no text/EXIF chunks are written
        ext = "png"
    else:
        img.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
        ext = "jpg"
    return out.getvalue(), ext, img.width, img.height


def save(data: bytes, ext: str) -> str:
    rel = f"support/{secrets.token_hex(16)}.{ext}"
    p = get_settings().private_upload_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    from . import storage
    storage.put(rel, data, private=True)
    p.write_bytes(data)
    return rel


def _path(rel: str) -> Path:
    if not rel or not _NAME.match(rel):
        raise HTTPException(404, "Attachment not found.")
    return get_settings().private_upload_path / rel


def read(rel: str) -> bytes:
    p = _path(rel)
    from . import storage
    if not p.is_file() and not storage.ensure_local(rel, private=True):
        raise HTTPException(404, "Attachment not found.")
    return p.read_bytes()


def delete(rel: str | None) -> None:
    if not rel:
        return
    try:
        _path(rel).unlink(missing_ok=True)
    except HTTPException:
        return
    from . import storage
    storage.remove(rel, private=True)
