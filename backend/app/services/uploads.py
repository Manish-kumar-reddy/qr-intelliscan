"""Safe image upload handling (validated & re-encoded with Pillow)."""
from __future__ import annotations

import io
import secrets

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import get_settings
from . import storage

MAX_BYTES = 5 * 1024 * 1024


async def save_image(file: UploadFile, folder: str, max_size: int = 800) -> str:
    raw = await file.read(MAX_BYTES + 1)
    return save_image_bytes(raw, folder, max_size)


def save_image_bytes(raw: bytes, folder: str, max_size: int = 800) -> str:
    """Validate and re-encode image bytes (from an upload or a Google Drive file); returns the stored path."""
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Image must be smaller than 5 MB.")
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        img = Image.open(io.BytesIO(raw))
    except (UnidentifiedImageError, OSError):
        raise HTTPException(422, "The uploaded file is not a valid image (PNG, JPEG or WebP).")
    if img.format not in ("PNG", "JPEG", "WEBP"):
        raise HTTPException(422, "Only PNG, JPEG or WebP images are supported.")
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((max_size, max_size))
    target_dir = get_settings().upload_path / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(12)}.jpg"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88, optimize=True)
    storage.put(f"{folder}/{name}", buf.getvalue(), private=False)
    (target_dir / name).write_bytes(buf.getvalue())
    return f"{folder}/{name}"


def delete_upload(rel_path: str | None) -> None:
    if not rel_path:
        return
    p = (get_settings().upload_path / rel_path).resolve()
    if get_settings().upload_path.resolve() in p.parents:
        p.unlink(missing_ok=True)
        storage.remove(rel_path, private=False)


def upload_url(rel_path: str | None) -> str | None:
    return f"/uploads/{rel_path}" if rel_path else None
