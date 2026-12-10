"""QR encoding using the Python `qrcode` library."""
from __future__ import annotations

import io
import re

import qrcode
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

LEVELS = {"L": ERROR_CORRECT_L, "M": ERROR_CORRECT_M, "Q": ERROR_CORRECT_Q, "H": ERROR_CORRECT_H}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def make_png(data: str, *, box_size: int = 10, border: int = 2, level: str = "M",
             fill: str = "#0B1530", back: str = "#FFFFFF") -> bytes:
    if not data or len(data) > 2000:
        raise ValueError("QR content must be between 1 and 2000 characters.")
    if not (_HEX.match(fill) and _HEX.match(back)):
        raise ValueError("Colours must be hex values like #112233.")
    qr = qrcode.QRCode(error_correction=LEVELS.get(level.upper(), ERROR_CORRECT_M),
                       box_size=max(2, min(box_size, 40)), border=max(1, min(border, 8)))
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color=fill, back_color=back)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
