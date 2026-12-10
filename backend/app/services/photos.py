"""Profile photos: strict validation, metadata removal, square crop, private storage until approval.

Every photo is decoded with Pillow, so the bytes must really be a JPEG, PNG or WebP image, whatever the file name
or content type says. Then it is re-encoded from pixels only. EXIF (GPS position, camera, date), XMP, ICC and
text chunks are therefore dropped. The EXIF orientation is applied first, so the face stays upright.

Pending photos (onboarding submissions, update requests) are kept in PRIVATE_UPLOAD_DIR. That folder is not served
by the public /uploads mount, so administrators can only see these photos through authenticated endpoints. On
approval a photo is copied to the public uploads folder used by profiles and ID cards, and the private copy is
deleted.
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
from . import storage

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000            # decompression-bomb guard (e.g. a 50000 x 50000 PNG of a few KB)
MIN_SIDE = 96
SIZE = 600                         # stored photos are SIZE x SIZE: the same shape on profiles and ID cards
FORMATS = {"JPEG", "PNG", "WEBP"}
_NAME = re.compile(r"^[a-z]+/[0-9a-f]{24}\.jpg$")


def clean(raw: bytes) -> bytes:
    """Validated, upright, square, metadata-free JPEG bytes. Raises HTTP 413 or 422 with a clear message."""
    if not raw:
        raise HTTPException(422, "The photo is empty.")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "The photo must be 5 MB or smaller.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(io.BytesIO(raw))
            fmt = probe.format
            if fmt not in FORMATS:
                raise HTTPException(422, "Only JPG, PNG or WebP photos are supported.")
            if probe.width * probe.height > MAX_PIXELS:
                raise HTTPException(422, "The photo has too many pixels. Use a photo under 40 megapixels.")
            probe.verify()                                  # structural check of the whole file
            img = Image.open(io.BytesIO(raw))
            img.load()                                      # full decode: truncated or corrupt data fails here
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError):
        raise HTTPException(422, "This file is not a valid JPG, PNG or WebP image.")
    img = ImageOps.exif_transpose(img)
    if min(img.size) < MIN_SIDE:
        raise HTTPException(422, f"The photo is too small. Use at least {MIN_SIDE} × {MIN_SIDE} pixels.")
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")             # transparent PNG/WebP: white background
        bg.paste(img, mask=img.split()[-1])
        img = bg
    img = ImageOps.fit(img.convert("RGB"), (SIZE, SIZE), Image.LANCZOS)   # centre square (already cropped in the app)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=88, optimize=True)  # no exif=/icc_profile= -> no metadata is written
    return out.getvalue()


def _root(private: bool) -> Path:
    s = get_settings()
    return s.private_upload_path if private else s.upload_path


def _path(rel: str, private: bool) -> Path:
    if not rel or not _NAME.match(rel):
        raise HTTPException(404, "Photo not found.")
    root = _root(private).resolve()
    p = (root / rel).resolve()
    if root not in p.parents:
        raise HTTPException(404, "Photo not found.")
    return p


def save(clean_jpeg: bytes, folder: str, *, private: bool) -> str:
    d = _root(private) / folder
    d.mkdir(parents=True, exist_ok=True)
    rel = f"{folder}/{secrets.token_hex(12)}.jpg"
    storage.put(rel, clean_jpeg, private=private)
    (_root(private) / rel).write_bytes(clean_jpeg)
    return rel


def save_private(raw: bytes, folder: str = "pending") -> str:
    return save(clean(raw), folder, private=True)


def read_private(rel: str) -> bytes:
    p = _path(rel, True)
    if not p.is_file() and not storage.ensure_local(rel, private=True):
        raise HTTPException(404, "Photo not found.")
    return p.read_bytes()


def delete(rel: str | None, *, private: bool) -> None:
    if not rel:
        return
    try:
        p = _path(rel, private)
    except HTTPException:
        return
    p.unlink(missing_ok=True)
    storage.remove(rel, private=private)


def publish(private_rel: str, folder: str) -> str:
    """Copy an approved private photo to the public uploads folder. The caller deletes the private copy after the
    database commit succeeds, so a rolled-back approval never loses the photo."""
    return save(read_private(private_rel), folder, private=False)
