"""Names in Indian scripts must be readable in PDF reports (right font, joined letters, no empty boxes)."""
import io

import pytest
from pypdf import PdfReader

from app.services import assessment_reports as ar, pdf_fonts as pf

NAMES = {"Devanagari": "क्षितिज श्रीवास्तव", "Bengali": "সৌরভ গঙ্গোপাধ্যায়", "Gurmukhi": "ਗੁਰਪ੍ਰੀਤ ਸਿੰਘ",
         "Gujarati": "કૃષ્ણકાંત પટેલ", "Oriya": "ଶ୍ରୀକାନ୍ତ ମହାପାତ୍ର", "Tamil": "ஸ்ரீனிவாசன்", "Telugu": "మనీష్ రెడ్డి",
         "Kannada": "ಶ್ರೀಕೃಷ್ಣ ಹೆಗ್ಡೆ", "Malayalam": "ശ്രീകുമാർ കൃഷ്ണൻ", "Arabic": "محمد عبداللہ خان",
         "OlChiki": "ᱥᱟᱱᱛᱟᱲᱤ", "MeeteiMayek": "ꯃꯤꯇꯩ ꯃꯌꯦꯛ"}


@pytest.mark.parametrize("script", NAMES)
def test_script_has_font_glyphs_and_shaping(script):
    import uharfbuzz as hb
    raw = ar._pdf("t", lambda para, table: [para(NAMES[script], "t"), table(["Name"], [[f"({NAMES[script]})"]], [300])], False)
    fonts = {f["/BaseFont"] for p in PdfReader(io.BytesIO(raw)).pages for f in (x.get_object() for x in p["/Resources"]["/Font"].values())}
    for weight in ("Regular", "Bold"):
        assert any(f"NotoSans{script}-{weight}" in f for f in fonts), fonts
        font = hb.Font(hb.Face(hb.Blob.from_file_path(str(pf.FONTS / f"NotoSans{script}-{weight}.ttf"))))
        buf = hb.Buffer()
        buf.add_str(f"({NAMES[script]})")
        buf.guess_segment_properties()
        hb.shape(font, buf)
        assert all(g.codepoint for g in buf.glyph_infos)                       # 0 = empty box


def test_letters_are_joined_in_the_pdf():
    """Drawn glyphs of क्ष: one joined form, not three separate letters."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import shapeFragWord
    from types import SimpleNamespace
    pf.register()
    pf.markup("क्ष")
    f = SimpleNamespace(fontName="QR-NotoSansDevanagari", fontSize=10)
    assert pdfmetrics.getFont(pf.BASE).shapable and pdfmetrics.getFont(f.fontName).shapable
    shaped = shapeFragWord([0, (f, "क्ष")])
    assert sum(1 for s in shaped[1][1].__shapeData__ if s.x_advance) == 1


def test_markup_is_escaped_and_split_by_word():
    m = pf.markup("<b>రెడ్డి & Co</b>")
    assert "<b>" not in m and "&amp;" in m and 'QR-NotoSansTelugu"' in m
    assert pf.markup("Plain Name") == "Plain Name" and pf.markup(None) == ""
    two = pf.markup("రెడ్డి/अनीता", bold=True)
    assert "NotoSansTelugu-Bold" in two and "NotoSansDevanagari-Bold" in two
