"""Credential information slip (A4 PDF) for an employee or student account.

The slip never contains a stored password - passwords are only kept as bcrypt hashes and cannot be read back.
It contains a password only when the caller has just generated a new temporary password in the same request
(shown once, like on screen). It never contains an activation link: links are single-use secrets delivered only
in the welcome e-mail body or copied by an administrator.
"""
from __future__ import annotations

import io
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

from .id_cards import card_logo, card_site

A4 = (1240, 1754)                                    # A4 at 150 dpi
NAVY, MUTED, BRAND, LINE, SOFT, AMBER = "#0B1530", "#5B6B8C", "#4F46E5", "#DCE3F0", "#EEF2FF", "#92400E"
M = 96                                               # page margin


def _f(size: int):
    return ImageFont.load_default(size=size)


def _wrap(d: ImageDraw.ImageDraw, text: str, size: int, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=_f(size)) <= width:
            line = trial
        else:
            if line:
                out.append(line)
            line = word
    if line:
        out.append(line)
    return out


def _fit(d: ImageDraw.ImageDraw, text: str, size: int, width: int) -> tuple[str, int]:
    while size > 16 and d.textlength(text, font=_f(size)) > width:
        size -= 2
    while d.textlength(text, font=_f(size)) > width and len(text) > 4:
        text = text[:-2].rstrip() + "…"
    return text, size


def status_text(state: str, *, link_expires: str | None = None, temp_expires: str | None = None) -> str:
    return {
        "active": "Active - sign in with your own password.",
        "temporary_password": f"Temporary password issued - you must choose a new password at first sign-in"
                              f"{f' (expires {temp_expires})' if temp_expires else ''}.",
        "link_sent": f"Activation pending - use the secure link in your welcome e-mail"
                     f"{f' (valid until {link_expires})' if link_expires else ''} to choose your password.",
        "link_expired": "Activation pending - the last activation link has expired. Ask your administrator for a "
                        "new one.",
        "no_link": "Activation pending - your administrator will send you an activation link by e-mail.",
    }.get(state, "Contact your administrator.")


def slip_pdf(*, company, kind: str, name: str, code: str, username: str, email: str | None, title: str, unit: str,
             joined: str | None, login_url: str, state: str, link_expires: str | None = None,
             temp_password: str | None = None, temp_expires: str | None = None,
             generated_at: datetime | None = None) -> bytes:
    page = Image.new("RGB", A4, "white")
    d = ImageDraw.Draw(page)
    w = A4[0] - 2 * M
    cname = company.name or "AI SAMRAT"

    # header band with the company logo (or name)
    d.rectangle([0, 0, A4[0], 200], fill=NAVY)
    logo = card_logo(company)
    if logo is not None:
        lg = logo.convert("RGBA")
        lg.thumbnail((420, 110))
        plate = Image.new("RGBA", (lg.width + 32, lg.height + 24), (255, 255, 255, 255))
        plate.alpha_composite(lg, (16, 12))
        page.paste(plate.convert("RGB"), (M, (200 - plate.height) // 2))
    else:
        d.text((M, 70), cname, font=_f(48), fill="white")
    conf = "CONFIDENTIAL"
    d.text((A4[0] - M - d.textlength(conf, font=_f(26)), 86), conf, font=_f(26), fill="#C7D2FE")

    y = 260
    d.text((M, y), "Account credential information", font=_f(50), fill=NAVY)
    y += 70
    for line in _wrap(d, f"QR IntelliScan sign-in details for {name}. Keep this slip private.", 26, w):
        d.text((M, y), line, font=_f(26), fill=MUTED)
        y += 36
    y += 28

    id_label = "Employee ID" if kind == "employee" else "Student ID"
    rows = [("Name", name), (id_label, code), ("Username", f"{username}  (not case-sensitive)"),
            ("Sign-in address", login_url), ("E-mail", email or "—"),
            ("Designation" if kind == "employee" else "Course / Program", title or "—"),
            ("Department" if kind == "employee" else "Batch", unit or "—")]
    if joined:
        rows.append(("Date of Joining", joined))
    row_h, label_w = 70, 330
    d.rounded_rectangle([M, y, M + w, y + row_h * len(rows)], radius=18, outline=LINE, width=3)
    for i, (k, v) in enumerate(rows):
        ry = y + i * row_h
        if i:
            d.line([M + 3, ry, M + w - 3, ry], fill=LINE, width=2)
        d.text((M + 28, ry + 22), k, font=_f(26), fill=MUTED)
        text, size = _fit(d, str(v), 30, w - label_w - 40)
        d.text((M + label_w, ry + (row_h - size) // 2 - 2), text, font=_f(size), fill=NAVY)
    y += row_h * len(rows) + 40

    # password / activation box
    if temp_password:
        box_h = 190
        d.rounded_rectangle([M, y, M + w, y + box_h], radius=18, fill="#FFFBEB", outline="#F59E0B", width=3)
        d.text((M + 28, y + 24), "Temporary password (shown once)", font=_f(26), fill=AMBER)
        d.text((M + 28, y + 66), temp_password, font=_f(52), fill=NAVY)
        d.text((M + 28, y + 138), f"Expires {temp_expires}. You must choose a new password when you first sign in."
               if temp_expires else "You must choose a new password when you first sign in.", font=_f(22), fill=AMBER)
        y += box_h + 30
    msg = status_text(state, link_expires=link_expires, temp_expires=temp_expires)
    lines = _wrap(d, msg, 27, w - 56)
    box_h = 70 + 38 * len(lines)
    d.rounded_rectangle([M, y, M + w, y + box_h], radius=18, fill=SOFT)
    d.text((M + 28, y + 22), "Account status", font=_f(24), fill=BRAND)
    for i, line in enumerate(lines):
        d.text((M + 28, y + 60 + i * 38), line, font=_f(27), fill=NAVY)
    y += box_h + 40

    notes = [
        "Sign in with your username (or e-mail) and your own password.",
        f"{cname} will never ask for your password by phone, e-mail or chat.",
        "Activation links work only once and expire. Never forward them.",
        "Your QR identity card is personal. Report a lost card to your administrator immediately.",
    ]
    d.text((M, y), "For your security", font=_f(30), fill=NAVY)
    y += 50
    for n in notes:
        for j, line in enumerate(_wrap(d, n, 25, w - 40)):
            if j == 0:
                d.ellipse([M + 4, y + 11, M + 14, y + 21], fill=BRAND)
            d.text((M + 34, y), line, font=_f(25), fill="#334155")
            y += 36
        y += 8

    foot = f"{cname}{(' · ' + card_site(company.website)) if card_site(company.website) else ''} · QR IntelliScan"
    if generated_at:
        foot += f" · generated {generated_at.strftime('%d/%m/%Y %I:%M %p')}"
    d.line([M, A4[1] - 120, A4[0] - M, A4[1] - 120], fill=LINE, width=2)
    d.text((M, A4[1] - 96), foot, font=_f(22), fill="#8A97B4")

    buf = io.BytesIO()
    page.save(buf, format="PDF", resolution=150)
    return buf.getvalue()
