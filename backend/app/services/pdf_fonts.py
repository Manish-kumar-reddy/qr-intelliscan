"""Fonts for generated PDFs: Latin plus every major Indian script.

A PDF font covers only a few scripts, so every word is set in the Noto Sans font of its script. Indian scripts also need shaping (vowel signs move, consonants join); reportlab does that with uharfbuzz.
The fonts are in app/assets/fonts (SIL Open Font License 1.1) and only the characters used are embedded.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
BASE, BOLD = "QR-NotoSans", "QR-NotoSans-Bold"
# script -> (font file, Unicode ranges).
SCRIPTS = {
    "NotoSansDevanagari": ((0x0900, 0x0963), (0x0966, 0x097F), (0xA8E0, 0xA8FF)),   # Hindi, Marathi, Sanskrit, Nepali, Konkani...
    "NotoSansBengali": ((0x0980, 0x09FF),),                                          # Bengali, Assamese
    "NotoSansGurmukhi": ((0x0A00, 0x0A7F),),                                         # Punjabi
    "NotoSansGujarati": ((0x0A80, 0x0AFF),),
    "NotoSansOriya": ((0x0B00, 0x0B7F),),                                            # Odia
    "NotoSansTamil": ((0x0B80, 0x0BFF),),
    "NotoSansTelugu": ((0x0C00, 0x0C7F),),
    "NotoSansKannada": ((0x0C80, 0x0CFF),),
    "NotoSansMalayalam": ((0x0D00, 0x0D7F),),
    "NotoSansArabic": ((0x0600, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFC)),   # Urdu, Kashmiri, Sindhi
    "NotoSansOlChiki": ((0x1C50, 0x1C7F),),                                          # Santali
    "NotoSansMeeteiMayek": ((0xAAE0, 0xAAFF), (0xABC0, 0xABFF)),                     # Manipuri
}
_CLASS = {f: "".join(f"\\U{a:08x}-\\U{b:08x}" for a, b in r) for f, r in SCRIPTS.items()}
_PATTERN = {f: re.compile(f"[{c}]") for f, c in _CLASS.items()}
_INDIC = re.compile("[" + "".join(_CLASS.values()) + "]")
_WORD = re.compile(r"\s+|\S+")


@lru_cache(maxsize=None)
def _register(file: str, weight: str) -> str:
    name = f"QR-{file}" + ("-Bold" if weight == "Bold" else "")
    pdfmetrics.registerFont(TTFont(name, str(FONTS / f"{file}-{weight}.ttf")))
    return name


@lru_cache(maxsize=1)
def register() -> None:
    """Registers the Latin fonts. Script fonts are loaded only when a text needs them."""
    _register("NotoSans", "Regular")
    _register("NotoSans", "Bold")
    pdfmetrics.registerFontFamily(BASE, normal=BASE, bold=BOLD, italic=BASE, boldItalic=BOLD)


def markup(text, bold: bool = False) -> str:
    """Escaped reportlab paragraph markup with the right font for every script in `text`."""
    text = "" if text is None else str(text)
    if not _INDIC.search(text):
        return escape(text).replace("\n", "<br/>")
    # reportlab shapes a whole word with one font, so the font is chosen per word. The script fonts also contain Latin
    # letters, digits and punctuation, which keeps words such as "(अनीता)" in one font.
    out = []
    for m in _WORD.finditer(text):
        word = m.group()
        for part in _by_script(word) if _INDIC.search(word) else [(None, word)]:
            file, t = part
            out.append(f'<font name="{_register(file, "Bold" if bold else "Regular")}">{escape(t)}</font>' if file else escape(t))
    return _visual_order("".join(out)).replace("\n", "<br/>")


def needs_shaping(marked: str) -> bool:
    return '<font name="QR-' in marked


def _by_script(word: str) -> list[tuple[str, str]]:
    """[(font, text)] - normally one item. Two Indian scripts written without a space are separated by a space."""
    cuts, cur = [], None
    for i, ch in enumerate(word):
        f = next((f for f, c in _PATTERN.items() if c.match(ch)), None)
        if f and f != cur:
            cuts.append((i if cur else 0, f))
            cur = f
    parts = [(f, word[i:cuts[k + 1][0] if k + 1 < len(cuts) else None]) for k, (i, f) in enumerate(cuts)]
    return [x for k, p in enumerate(parts) for x in ([(None, " ")] if k else []) + [p]]


_RTL = re.compile(r'(<font name="QR-NotoSansArabic(?:-Bold)?">[^<]*</font>)(?: +<font name="QR-NotoSansArabic(?:-Bold)?">[^<]*</font>)+')


def _visual_order(s: str) -> str:
    """Urdu reads right to left: shaping turns the letters of each word, the order of the words is set here."""
    return _RTL.sub(lambda m: " ".join(reversed(re.findall(r"<font[^>]*>[^<]*</font>", m.group()))), s)
