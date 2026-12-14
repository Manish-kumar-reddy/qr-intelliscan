"""Server-rendered employee QR codes and digital ID cards (PNG + print-ready A4 PDF) for bulk download."""
from __future__ import annotations

import io
import re
import zipfile

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..config import get_settings
from ..models import Employee
from .qr import make_png

W, H = 638, 1012                     # CR80 card (54 x 85.6 mm) at ~300 dpi
NAVY, NAVY_500, BRAND, BRAND_50, BRAND_700, LINE = "#0B1530", "#5B6B8C", "#4F46E5", "#EEF2FF", "#4338CA", "#DCE3F0"
# Employee cards are navy blue, intern cards royal purple (same layout, so both read as one company's cards). On the
# purple card INTERN is bold white on a darker label with a white line around it, so that it is read at a glance.
THEMES = {
    "navy": dict(head=NAVY, orb="#1B2A63", badge_bg="#26346B", badge_fg="white", badge_size=20, ink=NAVY, ink_soft=NAVY_500, accent=BRAND,
                 tag_bg=BRAND_50, tag_fg=BRAND_700, label="#8A97B4", line=LINE),
    "purple": dict(head="#7C3AED", orb="#6D28D9", badge_bg="#4C1D95", badge_fg="white", badge_line="white", badge_size=26,
                   qr="#000000", ink="#1E1033", ink_soft="#5B4B76", accent="#7C3AED", tag_bg="#F5F3FF", tag_fg="#6D28D9",
                   label="#84759E", line="#DDD6FE"),
}


def _font(size: int):
    return ImageFont.load_default(size=size)


def _fit(draw: ImageDraw.ImageDraw, text: str, size: int, max_w: int, min_size: int = 18):
    while size > min_size and draw.textlength(text, font=_font(size)) > max_w:
        size -= 2
    f = _font(size)
    while draw.textlength(text, font=f) > max_w and len(text) > 4:
        text = text[:-2].rstrip() + "…"
    return text, f


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    return ((parts[0][0] if parts else "?") + (parts[-1][0] if len(parts) > 1 else "")).upper()


def _photo(e: Employee, size: int, fill: str = BRAND) -> Image.Image:
    img = None
    if e.photo_path:
        from . import storage
        p = storage.ensure_local(e.photo_path, private=False)
        if p:
            try:
                img = ImageOps.fit(Image.open(p).convert("RGB"), (size, size))
            except OSError:
                img = None
    if img is None:
        img = Image.new("RGB", (size, size), fill)
        d = ImageDraw.Draw(img)
        d.text((size / 2, size / 2), _initials(e.full_name), font=_font(int(size * 0.38)), fill="white", anchor="mm")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def qr_png(url: str, fill: str = NAVY) -> bytes:
    return make_png(url, box_size=10, border=2, level="Q", fill=fill)


def _paste_logo(card: Image.Image, logo: Image.Image, box: tuple[int, int, int, int]) -> None:
    """Scale the logo proportionally (never stretched or cropped) to fit the box, vertically centred, left-aligned."""
    x0, y0, bw, bh = box
    scale = min(bw / logo.width, bh / logo.height)
    w, h = max(1, round(logo.width * scale)), max(1, round(logo.height * scale))
    img = logo.resize((w, h), Image.LANCZOS)
    card.paste(img, (x0, y0 + (bh - h) // 2), img)


def card_image(e: Employee, company_name: str, profile_url: str, site: str = "", *, badge: str = "EMPLOYEE",
               id_label: str = "Employee ID", logo: Image.Image | None = None, theme: str = "navy") -> Image.Image:
    """One CR80 card. `logo` is the company logo for dark backgrounds (the header is dark); without one the company
    name is printed instead. `theme`: navy (employees) or purple (interns). An intern card also prints the
    internship end date (`end_on`) under the date of joining."""
    t_ = THEMES.get(theme, THEMES["navy"])
    ink, soft, lab, line = t_["ink"], t_["ink_soft"], t_["label"], t_["line"]
    card = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(card)
    d.rectangle((0, 0, W, 236), fill=t_["head"])
    d.ellipse((W - 260, -140, W + 120, 200), fill=t_["orb"])
    if logo is not None:
        _paste_logo(card, logo, (32, 14, W - 250, 78))
    else:
        name, f = _fit(d, company_name or "Company", 34, W - 230)
        d.text((40, 52), name, font=f, fill="white", anchor="lm")
    d.rounded_rectangle((W - 186, 34, W - 36, 72), radius=19, fill=t_["badge_bg"], outline=t_.get("badge_line"),
                        width=2)
    big = t_["badge_size"] > 20
    d.text((W - 111, 53), badge, font=_font(t_["badge_size"]), fill=t_["badge_fg"], anchor="mm", stroke_width=int(big),
           stroke_fill=t_["badge_fg"])
    ph = 196
    d.ellipse(((W - ph) / 2 - 10, 140 - 10, (W + ph) / 2 + 10, 140 + ph + 10), fill="white")
    photo = _photo(e, ph, t_["accent"])
    card.paste(photo, ((W - ph) // 2, 140), photo)
    y = 140 + ph + 52
    t, f = _fit(d, e.full_name, 44, W - 80)
    d.text((W / 2, y), t, font=f, fill=ink, anchor="mm", stroke_width=1, stroke_fill=ink)
    t, f = _fit(d, e.designation or "", 27, W - 80)
    d.text((W / 2, y + 48), t, font=f, fill=soft, anchor="mm")
    dept, f = _fit(d, e.department or "", 22, W - 160)
    if dept:
        tw = d.textlength(dept, font=f)
        d.rounded_rectangle((W / 2 - tw / 2 - 16, y + 80, W / 2 + tw / 2 + 16, y + 118), radius=10, fill=t_["tag_bg"])
        d.text((W / 2, y + 99), dept, font=f, fill=t_["tag_fg"], anchor="mm")
    qr = Image.open(io.BytesIO(qr_png(profile_url, t_.get("qr", NAVY)))).convert("RGB").resize((300, 300), Image.NEAREST)
    qy = y + 140
    d.rounded_rectangle(((W - 330) / 2, qy - 15, (W + 330) / 2, qy + 315), radius=26, outline=line, width=3)
    card.paste(qr, ((W - 300) // 2, qy))
    ly = H - 120
    for x in range(40, W - 40, 16):
        d.line((x, ly, x + 8, ly), fill=line, width=2)
    joined, ends = getattr(e, "joined_on", None), getattr(e, "end_on", None)
    if joined and ends:
        # Four short lines: ID label, ID, joining date, end date (smaller, so the footer height is unchanged).
        d.text((40, ly + 18), id_label, font=_font(17), fill=lab, anchor="lm")
        code, f = _fit(d, e.employee_code, 26, W - 80 - 280)
        d.text((40, ly + 44), code, font=f, fill=ink, anchor="lm", stroke_width=1, stroke_fill=ink)
        t, f = _fit(d, f"Joined: {joined.strftime('%d/%m/%Y')}", 17, 280, 13)
        d.text((40, ly + 72), t, font=f, fill=soft, anchor="lm")
        t, f = _fit(d, f"Valid till: {ends.strftime('%d/%m/%Y')}", 17, 280, 13)
        d.text((40, ly + 96), t, font=f, fill=soft, anchor="lm")
    elif joined or ends:
        # Three lines on the left (ID label, ID, one date); the right-hand column is unchanged.
        d.text((40, ly + 24), id_label, font=_font(19), fill=lab, anchor="lm")
        code, f = _fit(d, e.employee_code, 28, W - 80 - 280)
        d.text((40, ly + 54), code, font=f, fill=ink, anchor="lm", stroke_width=1, stroke_fill=ink)
        label = f"Date of Joining: {joined.strftime('%d/%m/%Y')}" if joined else f"Valid till: {ends.strftime('%d/%m/%Y')}"
        t, f = _fit(d, label, 19, 280, 14)
        d.text((40, ly + 86), t, font=f, fill=soft, anchor="lm")
    else:
        d.text((40, ly + 30), id_label, font=_font(20), fill=lab, anchor="lm")
        d.text((40, ly + 62), e.employee_code, font=_font(28), fill=ink, anchor="lm", stroke_width=1,
               stroke_fill=ink)
    if site:
        d.text((W - 40, ly + 30), "Scan to verify", font=_font(20), fill=lab, anchor="rm")
        s, f = _fit(d, site, 22, 260)
        d.text((W - 40, ly + 62), s, font=f, fill=ink, anchor="rm")
    else:                                              # no (or only a placeholder) website: nothing invented
        d.text((W - 40, ly + 46), "Scan to verify", font=_font(22), fill=lab, anchor="rm")
    d.rectangle((0, H - 12, W, H), fill=t_["accent"])
    return card


_PLACEHOLDER = re.compile(r"(^|\.)(example\.(com|org|net)|example|localhost|test|invalid)$", re.I)


def card_logo(company) -> Image.Image | None:
    """The logo printed on the navy card header: the dark-background logo, else the regular one."""
    from . import branding
    return branding.image(company.logo_dark_path) or branding.image(company.logo_path)


def card_site(website: str | None) -> str:
    """The company website as printed on a card, or "" when it is empty or a placeholder such as
    www.example.com (never printed)."""
    site = re.sub(r"^https?://", "", (website or "").strip(), flags=re.I).rstrip("/")
    host = site.split("/")[0].split(":")[0].lower()
    if not host or "." not in host and host != "localhost" or _PLACEHOLDER.search(host):
        return ""
    return site


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def card_png(card: Image.Image) -> bytes:
    return _png(card)


def card_pdf(card: Image.Image) -> bytes:
    """One card as a PDF page of its real size (CR80, 54 x 85.6 mm at 300 dpi)."""
    buf = io.BytesIO()
    card.save(buf, format="PDF", resolution=300)
    return buf.getvalue()


def safe_name(e: Employee) -> str:
    return f"{e.employee_code}_{re.sub(r'[^A-Za-z0-9]+', '-', e.full_name).strip('-')[:40]}"


def qr_zip(employees: list[Employee], url_for) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for e in employees:
            z.writestr(f"qr/{safe_name(e)}.png", qr_png(url_for(e)))
    return buf.getvalue()


def cards_zip(employees: list[Employee], company_name: str, url_for, site: str = "", *, badge: str = "EMPLOYEE",
              id_label: str = "Employee ID", logo: Image.Image | None = None, theme: str = "navy") -> bytes:
    """Individual PNG cards plus one A4 PDF with 9 cards per page (cut along the card edges)."""
    buf = io.BytesIO()
    pages: list[Image.Image] = []
    pw, ph_, cw, ch = 1240, 1754, 319, 506          # A4 and CR80 at 150 dpi
    gx, gy = (pw - 3 * cw) // 4, (ph_ - 3 * ch) // 4
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, e in enumerate(employees):
            card = card_image(e, company_name, url_for(e), site, badge=badge, id_label=id_label, logo=logo,
                              theme=theme)
            z.writestr(f"id-cards/{safe_name(e)}.png", _png(card))
            if i % 9 == 0:
                pages.append(Image.new("RGB", (pw, ph_), "white"))
            r, c = divmod(i % 9, 3)
            x, y = gx + c * (cw + gx), gy + r * (ch + gy)
            pages[-1].paste(card.resize((cw, ch), Image.LANCZOS), (x, y))
            ImageDraw.Draw(pages[-1]).rectangle((x - 1, y - 1, x + cw, y + ch), outline="#C8D0E0")
        if pages:
            pdf = io.BytesIO()
            pages[0].save(pdf, format="PDF", save_all=True, append_images=pages[1:], resolution=150)
            z.writestr("id-cards-print-A4.pdf", pdf.getvalue())
    return buf.getvalue()
