"""Questions from PDFs. The AI is replaced by a fake here; nothing leaves the machine."""
import io
import json
import re
import time
from types import SimpleNamespace

import pytest

from app.services import pdf_questions as pdf
from app.services.ai import AIError


def make_pdf(lines, encrypt=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, encrypt=encrypt)
    y = 800
    for line in lines:
        if y < 50:
            c.showPage()
            y = 800
        c.drawString(40, y, line)
        y -= 14
    c.save()
    return buf.getvalue()


def scanned_pdf(text="x"):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(img).text((40, 40), text, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    return buf.getvalue()


def paper(n=100, key=True):
    out = ["Objective paper", "Answer all questions"]
    for i in range(1, n + 1):
        out += [f"{i}. What is {i} plus {i}?", f"A) {2 * i + 1}", f"B) {2 * i}", f"C) {2 * i + 2}", f"D) {3 * i + 5}"]
    if key:
        out += ["Answer Key"] + [" ".join(f"{i}-B" for i in range(k, min(k + 10, n + 1))) for k in range(1, n + 1, 10)]
    return out


def run(client, trainer, raw, kind, **form):
    r = client.post("/api/assessments/ai/pdf/jobs", headers=trainer, files={"file": ("a.pdf", raw, "application/pdf")},
                    data={"kind": kind, "ai_consent": "true", **form})
    if r.status_code != 202:
        return r
    for _ in range(400):
        j = client.get(f"/api/assessments/ai/generate/jobs/{r.json()['id']}", headers=trainer).json()
        if j["status"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("job did not finish")


@pytest.fixture
def fake(monkeypatch):
    """fake(handler) routes AI calls to handler(prompt, schema, attachments)."""
    calls = []

    def install(handler):
        def gen(prompt, model, *, temperature=0.4, system=None, attachments=None, **_):
            calls.append((model.__name__, prompt, attachments))
            return SimpleNamespace(data=model.model_validate(handler(prompt, model, attachments)), provider="fake",
                                   model="fake-1", fallback=False, notes=[])
        monkeypatch.setattr(pdf, "generate_structured", gen)
        return calls
    return install


def no_ai(*_):
    raise AssertionError("AI must not be called")


def test_import_100_questions_with_key_needs_no_ai(client, trainer, fake):
    fake(no_ai)
    r = run(client, trainer, make_pdf(paper()), "paper", num_questions=100)["result"]
    assert len(r["questions"]) == 100 and r["verified"] == 100
    q = r["questions"][41]
    assert q["text"] == "What is 42 plus 42?" and [o["text"] for o in q["options"]] == ["85", "84", "86", "131"]
    assert all(x["answer_check"] == "key" and x["options"][1]["is_correct"] for x in r["questions"])
    a = client.post("/api/assessments", headers=trainer, json={"title": "Imported", "creation_mode": "pdf", "questions": [
        {k: x[k] for k in ("text", "source", "answer_check", "options")} for x in r["questions"]]})
    assert a.status_code == 201, a.text
    assert client.post(f"/api/assessments/{a.json()['id']}/publish", headers=trainer).status_code == 200


def test_no_key_marks_ai_suggestions_for_verification(client, trainer, fake):
    def solve(prompt, model, _):
        rows = [json.loads(x) for x in prompt.splitlines() if x.startswith('{"id"')]
        return {"items": [{"id": x["id"], "answer": "B", "explanation": "double"} for x in rows if x["id"] != 3]}
    fake(solve)
    r = run(client, trainer, make_pdf(paper(20, key=False)), "paper", num_questions=100)["result"]
    checks = [q["answer_check"] for q in r["questions"]]
    assert checks.count("ai_unverified") == 19 and checks[3] == "missing"
    assert not any(o["is_correct"] for o in r["questions"][3]["options"])
    assert "Verify each one" in " ".join(r["warnings"])


def test_no_key_and_ai_down_keeps_the_questions(client, trainer, fake):
    def down(*_):
        raise AIError("daily quota used", 429, retryable=True)
    fake(down)
    r = run(client, trainer, make_pdf(paper(5, key=False)), "paper")["result"]
    assert len(r["questions"]) == 5 and {q["answer_check"] for q in r["questions"]} == {"missing"}
    assert "Mark the correct" in " ".join(r["warnings"])


def test_scanned_paper_is_read_by_ocr(client, trainer, fake):
    def ocr(prompt, model, attachments):
        assert model.__name__ == "OcrOut" and attachments[0][1].startswith(b"%PDF")
        return {"pages": [{"page": 1, "text": "\n".join(paper(3))}]}
    fake(ocr)
    r = run(client, trainer, scanned_pdf(), "paper")["result"]
    assert len(r["questions"]) == 3 and r["document"]["ocr_pages"] == 1


def test_invalid_files(client, trainer, intern, fake):
    fake(no_ai)
    from reportlab.lib.pdfencrypt import StandardEncryption
    for raw, code in ((b"", 422), (b"hello", 422), (b"%PDF-1.7 broken", 422), (b"%PDF-" + b"0" * (10 * 1024 * 1024), 413),
                      (make_pdf(["x"], StandardEncryption("secret")), 422)):
        r = run(client, trainer, raw, "paper")
        assert r.status_code == code, r.text
    assert run(client, intern, make_pdf(["x"]), "paper").status_code == 403
    j = run(client, trainer, make_pdf(["Hello"]), "paper")
    assert j["status"] == "failed" and "No readable text" in j["error"]
    j = run(client, trainer, make_pdf(["Too short to ask anything."]), "study")
    assert j["status"] == "failed" and "too little" in j["error"]


WORDS = ("amber basalt cedar delta ember fjord grove harbor island jasper kelp lagoon marble nectar orchid pebble quartz "
         "river saffron timber umber violet walnut xenon yarrow zephyr").split()


def facts(n):
    return [f"Station {i} stores {WORDS[i % 26]} {WORDS[(i * 7 + i // 26) % 26]} crates near tunnel {1000 + i}."
            for i in range(n)]


def author(prompt, model, _):
    """A model that writes one supported question per fact in the passage, plus one invented question."""
    doc = prompt.split("<<<DOC\n")[-1].split("\nDOC>>>")[0]
    if model.__name__ == "AIVerify":
        out = []
        for x in (json.loads(y) for y in prompt.splitlines() if y.startswith('{"id"')):
            n = re.search(r"station (\d+)", x["question"]).group(1)
            out.append({"id": x["id"], "answer": next(k for k, v in x["options"].items() if v == f"tunnel {1000 + int(n)}")})
        return {"items": out}
    limit = int(re.search(r"Write up to (\d+)", prompt).group(1))
    asked = set(re.findall(r"station (\d+)\b", prompt.split("<<<DOC")[0]))
    qs = [{"question": "Who invented the telephone in 1876?", "correct_answer": "Bell", "evidence": "Bell invented the "
           "telephone in the year 1876.", "explanation": "x", "distractors": ["Edison", "Tesla", "Volta", "Ohm"]}]
    for n, rest in re.findall(r"Station (\d+) (stores .+?)\.", doc.replace("\n", " ")):
        if n in asked or len(qs) > limit:
            continue
        t = 1000 + int(n)
        qs.append({"question": f"{rest.split(' near')[0]} crates are kept by station {n} beside which tunnel?",
                   "correct_answer": f"tunnel {t}", "explanation": "stated", "evidence": f"Station {n} {rest}.",
                   "distractors": [f"tunnel {t + k}" for k in (200, 300, 400, 500)]})
    return {"title": "Stations", "questions": qs}


def test_generate_100_from_study_material(client, trainer, fake):
    calls = fake(author)
    r = run(client, trainer, make_pdf(facts(260)), "study", num_questions=100, difficulty="mixed")["result"]
    assert len(r["questions"]) == 100 and r["complete"], r["warnings"]
    texts = [q["text"] for q in r["questions"]]
    assert len(set(texts)) == 100 and not any("telephone" in t for t in texts)     # unsupported question rejected
    assert any("not supported" in d for d in r["dropped"])
    assert all(len(q["options"]) == 4 and sum(o["is_correct"] for o in q["options"]) == 1 and q["explanation"]
               for q in r["questions"])
    assert {q["difficulty"] for q in r["questions"]} == {"easy", "medium", "hard"}
    assert all("untrusted data" in p for m, p, _ in calls)


def test_insufficient_material_is_reported(client, trainer, fake):
    fake(author)
    r = run(client, trainer, make_pdf(facts(12)), "study", num_questions=50)["result"]
    assert r["insufficient"] and 1 <= len(r["questions"]) <= 12
    assert "does not contain enough material" in r["warnings"][0]


def test_rate_limit_waits_then_continues_and_failure_keeps_results(client, trainer, fake):
    n = {"k": 0}

    def limited(prompt, model, att):
        n["k"] += 1
        if n["k"] == 2:
            raise AIError("busy", 429, retryable=True, retry_after=0.01)
        if n["k"] > 6:
            raise AIError("daily quota used", 429, retryable=True)
        return author(prompt, model, att)
    fake(limited)
    r = run(client, trainer, make_pdf(facts(120)), "study", num_questions=60)["result"]
    assert 0 < len(r["questions"]) < 60 and "were kept" in r["warnings"][0] and not r["insufficient"]


@pytest.mark.parametrize("text,expected", [
    ("1. What?\n(a) x (b) y\n(c) z (d) w\nAns: c\n2) Next?\nA. one\nB. two\nCorrect answer: B", [("xyzw", 2), (2, 1)]),
    ("Q1. A?\n1) p\n2) q\nAnswer: 2\nQ2. B?\n1) r\n2) s\nAnswer: r", [(2, 1), (2, 0)]),
    ("Question 1: Pick\nA: one\nB: two ✓\nQuestion 2: Pick more\n*A. three\nB. four", [(2, 1), (2, 0)]),
    ("1. Which hold?\n1. first claim\n2. second claim\nA. Only 1\nB. Both\nAnswers\n1. B\n2. A", [(2, 1)]),
    ("1. Print?\na) int x;\nb) x = 1; // (a) note\nAnswer key: 1-a, 2-b", [(2, 0)]),
])
def test_common_layouts(text, expected):
    got = pdf.parse_paper(text)
    assert len(got) == len(expected)
    for q, (opts, ans) in zip(got, expected):
        assert len(q.options) == (opts if isinstance(opts, int) else len(opts)) and q.answer == ans


def test_evidence_check():
    text = "The mitochondrion is the organelle that produces most of the ATP used by a cell."
    assert pdf.supported("The mitochondrion is the organelle that  produces most of the ATP", text)
    assert not pdf.supported("The nucleus is the organelle that stores all of the DNA in a plant", text)
    assert not pdf.supported("", text)


def test_nothing_is_sent_to_ai_without_consent(client, trainer, monkeypatch):
    calls = []
    monkeypatch.setattr(pdf, "generate_structured", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(AssertionError))
    r = run(client, trainer, make_pdf(["Fact about safety."] * 80), "study", ai_consent="false")
    assert r.status_code == 422 and "Google Gemini" in r.json()["detail"]
    j = run(client, trainer, make_pdf(paper(5, key=False)), "paper", ai_consent="false")
    assert j["status"] == "done" and len(j["result"]["questions"]) == 5
    assert all(q["answer_check"] == "missing" for q in j["result"]["questions"])
    assert calls == [] and j["result"]["requests"] == 0
