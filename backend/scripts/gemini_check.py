"""Live Gemini check - run after putting GEMINI_API_KEY in backend/.env:

    cd backend && .venv/bin/python -m scripts.gemini_check          # full check
    cd backend && .venv/bin/python -m scripts.gemini_check --ping   # steps 1-2 only (models + one tiny request each)

1. Lists the models your key can use (Google's models.list) and shows the configured free-tier chain.
2. Sends one tiny JSON request to each chain model and prints its latency (or the exact error, e.g. 503/504).
3. Mode A distractors (programming, maths, GK) through the app's real endpoint.
4. Mode B question generation with 2, 4, 6 and 10 options; every question is validated (option count, exactly one
   correct answer, distinct non-empty options, explanation present).

Ollama is switched off for this run, so a pass proves Gemini itself answered. About 12-16 free-tier requests in total.
The key is never printed. Nothing is written to your database (it runs on a throwaway copy).
"""
import os
import sys
import tempfile
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update({"DATABASE_URL": f"sqlite:///{tmp / 'check.db'}", "LEGACY_DB_PATH": str(tmp / "none.db"),
                   "UPLOAD_DIR": str(tmp / "uploads"), "SEED_DEMO_DATA": "true", "APP_ENV": "development",
                   "AI_FALLBACK_PROVIDER": "none"})          # prove Gemini itself answers
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services import ai  # noqa: E402

s = get_settings()
st = ai.ai_status()
print(f"Provider: {st['provider']} · primary model: {st['model']} · key present: {bool(s.resolved_gemini_key)}")
if st["provider"] != "gemini" or not st["primary_ready"]:
    sys.exit(f"Gemini is not ready: {st['hint']}")

# ---- 1. models available to this key ---------------------------------------------------------------------------
avail = ai.available_models(refresh=True)
if avail is None:
    print("\n[1] Could not list models (network or key problem) - continuing with the configured chain.")
else:
    text_models = sorted(m for m in avail if m.startswith(("gemini", "gemma")))
    free = [m for m in text_models if ai.free_tier_model(m)]
    print(f"\n[1] {len(text_models)} Gemini/Gemma generateContent models on this key; free-tier text models allowed "
          f"by the app: {', '.join(free)}")
configured = s.resolved_gemini_models
print(f"    Configured chain: {' -> '.join(configured)}")
for m in configured:
    if not ai.free_tier_model(m):
        print(f"    ! {m} is not a free-tier text model - skipped by the app")
    elif avail is not None and m not in avail:
        print(f"    ! {m} is not available to this key - skipped by the app")

# ---- 2. one tiny request per model -----------------------------------------------------------------------------
print("\n[2] Simple generation request per model:")
PING_SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
msgs = [{"role": "user", "content": 'What is 2+3? Reply as JSON {"answer": "<number>"}.'}]
healthy = []
for m in configured:
    if not ai.free_tier_model(m) or (avail is not None and m not in avail):
        continue
    t = time.perf_counter()
    try:
        out = ai._extract_json(ai._call_gemini(msgs, PING_SCHEMA, 0.0, m))
        print(f"    OK    {m:<24} {time.perf_counter() - t:5.1f}s  answer={out.get('answer')!r}")
        healthy.append(m)
    except ai.AIError as e:
        print(f"    FAIL  {m:<24} {time.perf_counter() - t:5.1f}s  {e.message[:140]}")
if not healthy:
    sys.exit("\nNo Gemini model answered the simple request - Google is overloaded or the key has no free quota "
             "right now. Try again in a few minutes.")
print(f"    {len(healthy)}/{len([m for m in configured if ai.free_tier_model(m)])} models answered.")
if "--ping" in sys.argv:
    sys.exit(0)

# Pings put failing models on cooldown, which is exactly what the app does - generation now goes straight to a
# healthy model instead of waiting on an overloaded one.


def problems(q: dict, n_opts: int) -> list[str]:
    p, opts = [], q.get("options", [])
    if len(opts) != n_opts:
        p.append(f"{len(opts)} options, expected {n_opts}")
    if sum(bool(o.get("is_correct")) for o in opts) != 1:
        p.append("not exactly one correct answer")
    texts = [str(o.get("text", "")).strip().lower() for o in opts]
    if any(not t for t in texts):
        p.append("empty option")
    if len(set(texts)) != len(texts):
        p.append("duplicate options")
    if not str(q.get("text", "")).strip():
        p.append("empty question")
    if not str(q.get("explanation", "")).strip():
        p.append("no explanation")
    return p


fails = 0
used: dict[str, int] = {}
with TestClient(app) as c:
    tok = c.post("/api/auth/login", json={"username": "trainer", "password": s.demo_password}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}

    print("\n[3] Mode A - distractors for a given question and answer:")
    for q, a, n in [('Java: System.out.print(10+"hi");', "10hi", 4), ("12 x 12", "144", 6),
                    ("Who wrote 'Gitanjali'?", "Rabindranath Tagore", 4)]:
        r = c.post("/api/assessments/ai/distractors", headers=h, json={"question": q, "correct_answer": a, "num_options": n})
        if r.status_code != 200:
            fails += 1
            print(f"    FAIL  {q} -> {r.status_code} {r.json().get('detail')}")
            continue
        b = r.json()
        texts = [o["text"] for o in b["options"]]
        bad = len(texts) != n or len({t.lower() for t in texts}) != n or sum(o["is_correct"] for o in b["options"]) != 1
        fails += bad
        used[b["model"]] = used.get(b["model"], 0) + 1
        print(f"    {'FAIL' if bad else 'OK  '}  {q} -> {texts}  ({b['model']}, {b['latency_ms']} ms)")

    print("\n[4] Mode B - full question generation:")
    for topic, n, opts in [("Basic algebra", 2, 2),
                           ("Java programming: output of short code snippets", 2, 4),
                           ("Aptitude: time and work, percentages", 2, 6),
                           ("World geography general knowledge", 2, 10)]:
        t = time.perf_counter()
        r = c.post("/api/assessments/ai/generate", headers=h,
                   json={"topic": topic, "difficulty": "medium", "num_questions": n, "num_options": opts})
        secs = time.perf_counter() - t
        if r.status_code != 200:
            fails += 1
            print(f"\n    FAIL  {topic} ({n} q, {opts} options): {r.status_code} {r.json().get('detail')}")
            continue
        b = r.json()
        used[b["model"]] = used.get(b["model"], 0) + 1
        print(f"\n    {topic} - {n} q x {opts} options -> {len(b['questions'])} returned in {secs:.1f}s "
              f"by {b['provider']}/{b['model']}" + (f" (repaired {b['repaired']})" if b.get("repaired") else ""))
        if b.get("notes"):
            print(f"      note: {b['notes']}")
        if len(b["questions"]) != n:
            fails += 1
            print(f"      FAIL  expected {n} questions")
        for q in b["questions"]:
            bad = problems(q, opts)
            fails += bool(bad)
            right = next((o["text"] for o in q["options"] if o["is_correct"]), "?")
            print(f"      {'FAIL ' + '; '.join(bad) if bad else 'OK'}  Q: {q['text'][:100]}")
            print(f"         options: {[o['text'] for o in q['options']]}")
            print(f"         answer: {right} | why: {q['explanation'][:120]}")
        if b["warnings"]:
            print("      warnings:", b["warnings"])

print("\nAnswered by: " + ", ".join(f"{m} x{k}" for m, k in used.items()))
if any(not m.startswith(("gemini", "gemma")) for m in used):
    fails += 1
    print("FAIL: a non-Gemini model answered")
print("\nALL GEMINI CHECKS PASSED - Gemini generated valid questions" if not fails else f"\n{fails} check(s) failed")
sys.exit(1 if fails else 0)
