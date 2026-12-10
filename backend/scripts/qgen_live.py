"""Live Mode B check against the real Gemini API (free tier only; Ollama switched off for this run):

    cd backend && .venv/bin/python -m scripts.qgen_live            # all four runs (about 25-45 requests)
    cd backend && .venv/bin/python -m scripts.qgen_live dsa        # only the DSA Graphs 5 x 4 case

Uses the app's job endpoint (the same path as the editor, with live progress), on a throwaway database copy.
Each run checks: exact question count, exact option count, one correct answer, no duplicate or equivalent options
(symbolic for formulas such as O(V+E)), explanation present, no duplicate questions. The key is never printed.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update({"DATABASE_URL": f"sqlite:///{tmp / 'check.db'}", "LEGACY_DB_PATH": str(tmp / "none.db"),
                   "UPLOAD_DIR": str(tmp / "uploads"), "SEED_DEMO_DATA": "true", "APP_ENV": "development",
                   "AI_FALLBACK_PROVIDER": "none"})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services import distractors as dx  # noqa: E402

RUNS = [
    ("dsa", "DSA Graphs", "medium", 5, 4),
    ("10", "Python programming: output of short code snippets", "hard", 10, 6),
    ("20", "Quantitative aptitude: percentages, ratios, time and work, speed and distance", "easy", 20, 4),
    ("30", "World geography and general science general knowledge", "medium", 30, 5),
]


def problems(q: dict, opts: int) -> list[str]:
    p, texts = [], [o["text"] for o in q["options"]]
    if len(texts) != opts:
        p.append(f"{len(texts)} options")
    if sum(o["is_correct"] for o in q["options"]) != 1:
        p.append("not exactly one correct")
    keys = {dx.expr_key(t) if dx.is_term(t) else dx.answer_key(t) for t in texts}
    if len(keys) != len(texts) or any(not t.strip() for t in texts):
        p.append("duplicate/empty option")
    if not q["explanation"].strip():
        p.append("no explanation")
    return p


s = get_settings()
only = set(sys.argv[1:])
total_fail = 0
with TestClient(app) as c:
    tok = c.post("/api/auth/login", json={"username": "trainer", "password": s.demo_password}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    for key, topic, diff, n, opts in RUNS:
        if only and key not in only:
            continue
        t0 = time.perf_counter()
        print(f"\n=== {topic} — {n} {diff} questions × {opts} options ===", flush=True)
        j = c.post("/api/assessments/ai/generate/jobs", headers=h,
                   json={"topic": topic, "difficulty": diff, "num_questions": n, "num_options": opts}).json()
        last = ""
        while j["status"] == "running":
            time.sleep(1)
            j = c.get(f"/api/assessments/ai/generate/jobs/{j['id']}", headers=h).json()
            if j.get("message") and j["message"] != last:
                last = j["message"]
                print(f"  progress: {last}", flush=True)
        if j["status"] != "done":
            total_fail += 1
            print(f"  FAILED: {j['status']} {j.get('error')}")
            continue
        r = j["result"]
        qs = r["questions"]
        bad = [(q["text"][:80], problems(q, opts)) for q in qs if problems(q, opts)]
        dup_q = len({dx.answer_key(q["text"]) for q in qs}) != len(qs)
        ok = len(qs) == n and not bad and not dup_q
        total_fail += not ok
        print(f"  {'PASS' if ok else 'FAIL'}: {len(qs)}/{n} questions, {r['verified']} answer-checked, "
              f"{len(r['dropped'])} rejected and replaced, {r['requests']} requests, "
              f"{time.perf_counter() - t0:.0f}s, model {r['model']}{' (fallback used)' if r['notes'] else ''}")
        for t, p in bad:
            print(f"    invalid: {t} -> {p}")
        if dup_q:
            print("    duplicate questions")
        for d in r["dropped"][:6]:
            print(f"    rejected: {d[:150]}")
        for w in r["warnings"]:
            print(f"    warning: {w[:200]}")
        for q in qs[: (n if key == "dsa" else 3)]:
            right = next(o["text"] for o in q["options"] if o["is_correct"])
            print(f"    Q: {q['text'][:150]}\n       options: {[o['text'] for o in q['options']]}\n"
                  f"       answer: {right} | why: {q['explanation'][:170]}")
print("\nALL LIVE GENERATION RUNS PASSED" if not total_fail else f"\n{total_fail} run(s) failed")
sys.exit(1 if total_fail else 0)
