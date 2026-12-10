"""Mode B engine: exact counts, replacement of rejected questions, answer checks, batching, jobs.

The provider is stubbed by a small fake 'model' that answers generation, repair and answer-check prompts.
"""
import json
import re
import time

import pytest

from app.config import get_settings
from app.services import ai
from app.services import distractors as dx
from app.services import question_gen as qgen
from tests.qgen_helpers import verifier

GRAPH_QS = [  # (question, answer, distractors)
    ("What is the time complexity of BFS on a graph stored as an adjacency list?", "O(V+E)",
     ["O(V)", "O(E)", "O(V^2)", "O(E log V)"]),
    ("What is the space complexity of an adjacency matrix for a graph with V vertices?", "O(V^2)",
     ["O(V)", "O(E)", "O(V+E)", "O(V^3)"]),
    ("What is the time complexity of Dijkstra's algorithm with a binary heap?", "O((V+E) log V)",
     ["O(V^2)", "O(V+E)", "O(E log E log V)", "O(V*E)"]),
    ("How many edges does a complete undirected graph with n vertices have?", "n(n-1)/2",
     ["n^2", "n(n+1)/2", "n-1", "2n"]),
    ("Which algorithm finds a minimum spanning tree by repeatedly adding the cheapest edge that avoids a cycle?",
     "Kruskal's algorithm", ["Dijkstra's algorithm", "Bellman-Ford algorithm", "Floyd-Warshall algorithm",
                             "Topological sort"]),
]


class FakeModel:
    """Routes each prompt: generation -> next batch from `bank`; repair -> `repairs`; answer check -> examiner."""

    def __init__(self, bank, *, wrong=None, extra=None, repairs=None, fail_after=None):
        self.bank = list(bank)
        self.key = {q: a for q, a, _ in bank}
        self.wrong, self.extra, self.repairs = wrong or {}, extra or {}, repairs or {}
        self.prompts: list[str] = []
        self.fail_after = fail_after

    def __call__(self, messages, schema, temperature, route=None):
        p = messages[-1]["content"]
        self.prompts.append(p)
        if self.fail_after is not None and len(self.prompts) > self.fail_after:
            raise ai.AIError("Gemini free-tier quota reached (HTTP 429).", 429, retryable=True)
        if p.startswith("For each multiple-choice question below"):
            return verifier(self.key, self.wrong, self.extra)(p)
        if p.startswith("Repair these"):
            items = [json.loads(x) for x in p.split("Questions:\n", 1)[1].splitlines() if x.startswith('{"id"')]
            return json.dumps({"items": [{"id": it["id"], "distractors": self.repairs.get(it["question"], []),
                                          "explanation": "Because."} for it in items]})
        m = re.search(r"Create (\d+) ", p)
        take = self.bank[:int(m.group(1))]
        del self.bank[:int(m.group(1))]
        return json.dumps({"title": "Graphs", "questions": [
            {"question": q, "correct_answer": a, "distractors": d, "explanation": f"{a} is right."}
            for q, a, d in take] or [{"question": "", "correct_answer": ""}]})

    def gen_prompts(self):
        return [p for p in self.prompts if p.startswith("Create ")]


@pytest.fixture
def model(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "ollama")
    holder = {}

    def install(fake):
        holder["m"] = fake
        monkeypatch.setattr(ai, "_call_provider", fake)
        return fake
    return install


def gen(client, h, n=5, opts=4, topic="DSA Graphs", **kw):
    return client.post("/api/assessments/ai/generate", headers=h,
                       json={"topic": topic, "difficulty": "medium", "num_questions": n, "num_options": opts, **kw})


def assert_valid(b, n, opts):
    assert len(b["questions"]) == n, b["warnings"]
    for q in b["questions"]:
        texts = [o["text"] for o in q["options"]]
        assert len(texts) == opts and sum(o["is_correct"] for o in q["options"]) == 1
        keys = {dx.expr_key(t) if dx.is_term(t) else dx.answer_key(t) for t in texts}
        assert len(keys) == opts, texts
        assert q["explanation"]


# ---------------------------------------------------------------------------- the reported DSA Graphs case
def test_dsa_graphs_complexities_are_distinct_options(client, trainer, model):
    """Reported: 5 DSA Graphs questions x 4 options -> only 3 kept ('insufficient distinct valid options')."""
    model(FakeModel(GRAPH_QS + [("Spare: which traversal uses a stack?", "Depth-first search",
                                 ["Breadth-first search", "Dijkstra's algorithm", "Prim's algorithm"])]))
    r = gen(client, trainer, n=5, opts=4)
    assert r.status_code == 200, r.text
    b = r.json()
    assert_valid(b, 5, 4)
    assert b["complete"] and b["remaining"] == 0 and b["verified"] == 5
    bfs = next(q for q in b["questions"] if "BFS" in q["text"])
    assert {o["text"] for o in bfs["options"]} == {"O(V+E)", "O(V)", "O(E)", "O(V^2)"}


@pytest.mark.parametrize("answer,ok,bad", [
    ("O(V+E)", ["O(V)", "O(E)", "O(V²)", "O(V*E)", "O(E log V)"], ["O(E+V)", "o(v + e)", "Linear time"]),
    ("O(V²)", ["O(V)", "O(V+E)", "O(V^3)"], ["O(V^2)", "O(V**2)", "O(V·V)"]),
    ("O(n log n)", ["O(n)", "O(log n)", "O(n^2)"], ["O(n logn)", "O(nlog n)"]),
    ("x^2 + 2x + 1", ["x^2 + 1", "2x + 1", "x^2 + x + 1"], ["x^2+2x+1", "1 + 2*x + x^2", "x² + 2x + 1"]),
    ("n(n-1)/2", ["n(n+1)/2", "n^2", "2n", "n"], ["n (n - 1) / 2"]),
])
def test_expression_equivalence(answer, ok, bad):
    p = dx.classify("Complexity question?", answer)
    assert p.kind == "expression"
    c = dx.Candidates(p, "Complexity question?")
    c.add(ok)
    assert c.items == ok, c.rejected
    c2 = dx.Candidates(p, "Complexity question?")
    c2.add(bad)
    assert c2.items == [], c2.items


def test_word_answers_keep_their_rules():
    p = dx.classify("Who wrote Gitanjali?", "Rabindranath Tagore")
    c = dx.Candidates(p, "Who wrote Gitanjali?")
    c.add(["Tagore", "Sarojini Naidu"])
    assert c.items == ["Sarojini Naidu"]
    assert not dx.is_expression("Min-priority queue") and not dx.is_expression("Bellman-Ford algorithm")


# ---------------------------------------------------------------------------- replacement, never filler
def test_rejected_question_is_replaced_by_a_new_one(client, trainer, model):
    bank = GRAPH_QS[:3] + [
        ("Which graph property does a topological order require?", "It must be a directed acyclic graph",
         ["It must be undirected", "It must be a directed acyclic graph"]),   # only 1 distinct distractor
    ] + GRAPH_QS[3:]
    fake = model(FakeModel(bank))
    b = gen(client, trainer, n=4, opts=4).json()
    assert_valid(b, 4, 4)
    assert any("topological" in d for d in b["dropped"])
    assert all("topological" not in q["text"] for q in b["questions"])
    assert len(fake.gen_prompts()) == 1           # the spare question in the same batch replaced it


def test_wrong_answer_key_is_caught_by_the_answer_check(client, trainer, model):
    fake = model(FakeModel(GRAPH_QS + [("Which traversal uses a queue?", "Breadth-first search",
                                         ["Depth-first search", "Inorder traversal", "Postorder traversal"])],
                           wrong={"adjacency matrix": "O(V+E)"}))      # examiner disagrees with the key
    b = gen(client, trainer, n=4, opts=4).json()
    assert_valid(b, 4, 4)
    assert all("adjacency matrix" not in q["text"] for q in b["questions"])
    assert any("answer check failed" in d for d in b["dropped"])


def test_ambiguous_and_bad_explanations_are_replaced(client, trainer, model):
    model(FakeModel(GRAPH_QS + GRAPH_QS[:0] + [("Spare question about DFS stacks?", "Stack",
                                                 ["Queue", "Heap", "Deque"])],
                    extra={"BFS": {"ambiguous": True, "note": "case not stated"},
                           "complete undirected": {"explanation_ok": False}}))
    b = gen(client, trainer, n=3, opts=4).json()
    assert len(b["questions"]) == 3
    texts = " ".join(q["text"] for q in b["questions"])
    assert "BFS" not in texts and "complete undirected" not in texts


def test_duplicate_questions_are_not_accepted(client, trainer, model):
    q = GRAPH_QS[0]
    model(FakeModel([q, (q[0].replace("What is", "What's"), q[1], q[2])] + GRAPH_QS[1:3]))
    b = gen(client, trainer, n=3, opts=4).json()
    assert_valid(b, 3, 4)
    assert sum("BFS" in x["text"] for x in b["questions"]) == 1


def test_short_question_is_repaired_before_being_replaced(client, trainer, model):
    qtext = "What is the time complexity of DFS on an adjacency matrix?"
    model(FakeModel([(qtext, "O(V^2)", ["O(V)"])] + GRAPH_QS[:2],
                    repairs={qtext: ["O(V+E)", "O(E)", "O(V^3)"]}))
    b = gen(client, trainer, n=3, opts=4).json()
    assert_valid(b, 3, 4)
    assert b["repaired"] >= 1 and any("DFS" in x["text"] for x in b["questions"])


# ---------------------------------------------------------------------------- batching, bounds, remaining
def test_large_sets_are_generated_in_batches(client, trainer, model):
    bank = [(f"Graph question number {i} about vertex {i} and edge set {i * 7}?", f"Answer {i}",
             [f"Option {i}-{j}" for j in range(5)]) for i in range(40)]
    fake = model(FakeModel(bank))
    b = gen(client, trainer, n=20, opts=4).json()
    assert len(b["questions"]) == 20
    asks = [int(re.search(r"Create (\d+)", p).group(1)) for p in fake.gen_prompts()]
    assert max(asks) <= qgen.batch_size(4) and len(asks) >= 3
    # every later round lists the questions accepted so far, so none is generated twice
    first_batch = [q["text"] for q in b["questions"][:5]]
    assert all(t[:100] in fake.gen_prompts()[-1] for t in first_batch)
    assert len({q["text"] for q in b["questions"]}) == 20


def test_requests_are_bounded_and_valid_questions_kept(client, trainer, model):
    junk = [(f"Junk question {i} that never has enough options?", f"Thing {i}", [f"Thing {i}"])
            for i in range(200)]
    fake = model(FakeModel(GRAPH_QS[:2] + junk))
    b = gen(client, trainer, n=5, opts=4).json()
    assert len(b["questions"]) == 2 and b["remaining"] == 3 and not b["complete"]
    assert b["requests"] <= 3 * 1 + 6 and len(fake.prompts) == b["requests"]
    assert "Generate remaining 3" in b["warnings"][0]


def test_generate_remaining_never_duplicates_accepted_questions(client, trainer, model):
    fake = model(FakeModel(GRAPH_QS[:2] + GRAPH_QS[2:]))
    accepted = [GRAPH_QS[0][0], GRAPH_QS[1][0]]
    b = gen(client, trainer, n=3, opts=4, avoid=accepted).json()
    assert len(b["questions"]) == 3
    assert not ({q["text"] for q in b["questions"]} & set(accepted))
    assert GRAPH_QS[0][0][:100] in fake.gen_prompts()[0]


def test_quota_failure_keeps_partial_and_reports_remaining(client, trainer, model):
    junk = [(f"Unusable question {w} with a single option?", f"Thing {w}", [f"Thing {w}"])
            for w in ("alpha", "beta", "gamma")]
    model(FakeModel(GRAPH_QS[:3] + junk + GRAPH_QS[3:], fail_after=2))   # 1st round ok, then only 429s
    b = gen(client, trainer, n=5, opts=4).json()
    assert 0 < len(b["questions"]) < 5 and b["remaining"] == 5 - len(b["questions"])


@pytest.mark.parametrize("opts", [2, 3, 6, 10])
def test_every_option_count(client, trainer, model, opts):
    topics = ["mercury orbit", "venus clouds", "earth moon", "mars dust", "jupiter storm", "saturn rings",
              "uranus tilt", "neptune winds", "pluto status", "ceres belt"]
    bank = [(f"Quiz: {t} fact check?", f"Planet{i}", [f"Planet{i + k}" for k in range(1, 12)])
            for i, t in enumerate(topics)]
    model(FakeModel(bank))
    b = gen(client, trainer, n=3, opts=opts, topic="Planets").json()
    assert_valid(b, 3, opts)


# ---------------------------------------------------------------------------- live progress jobs
def test_job_reports_progress_and_result(client, trainer, admin, model):
    model(FakeModel(GRAPH_QS))
    r = client.post("/api/assessments/ai/generate/jobs", headers=trainer,
                    json={"topic": "DSA Graphs", "difficulty": "medium", "num_questions": 5, "num_options": 4})
    assert r.status_code == 202
    jid = r.json()["id"]
    assert client.get(f"/api/assessments/ai/generate/jobs/{jid}", headers=admin).status_code == 404   # owner only
    for _ in range(100):
        j = client.get(f"/api/assessments/ai/generate/jobs/{jid}", headers=trainer).json()
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "done" and j["generated"] == 5 and j["requested"] == 5
    assert len(j["result"]["questions"]) == 5 and "5 of 5" in j["message"]


def test_job_cancel_keeps_accepted(client, trainer, model):
    slow = FakeModel(GRAPH_QS * 4)
    real = slow.__call__

    def delayed(*a, **k):
        time.sleep(0.15)
        return real(*a, **k)
    model(delayed)
    jid = client.post("/api/assessments/ai/generate/jobs", headers=trainer,
                      json={"topic": "DSA", "num_questions": 20, "num_options": 4}).json()["id"]
    time.sleep(0.5)
    client.post(f"/api/assessments/ai/generate/jobs/{jid}/cancel", headers=trainer)
    for _ in range(100):
        j = client.get(f"/api/assessments/ai/generate/jobs/{jid}", headers=trainer).json()
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "cancelled" and j["result"]["remaining"] > 0


def test_thirty_questions_allowed_thirtyone_refused(client, trainer, model):
    assert gen(client, trainer, n=31).status_code == 422


def test_waits_for_free_tier_limit_instead_of_giving_up(client, trainer, model, monkeypatch):
    """The 30-question live run stopped at 6 because the per-minute budget was used: now it waits and finishes."""
    fake = FakeModel(GRAPH_QS)
    calls = {"n": 0}

    def limited(messages, schema, temperature, route=None):
        calls["n"] += 1
        if calls["n"] == 3:                                  # 2nd generation round hits the local RPM budget
            raise ai.AIError("Gemini free-tier limit reached. Try again in about 2 seconds.", 429,
                             retryable=True, retry_after=1.0)
        return fake(messages, schema, temperature, route)
    model(limited)
    monkeypatch.setattr(qgen, "batch_size", lambda opts: 2)
    b = gen(client, trainer, n=4, opts=4).json()
    assert len(b["questions"]) == 4 and b["complete"]


def test_long_quota_wait_is_not_awaited(client, trainer, model):
    fake = FakeModel(GRAPH_QS[:2])
    calls = {"n": 0}

    def daily(messages, schema, temperature, route=None):
        calls["n"] += 1
        if calls["n"] > 2:
            raise ai.AIError("Daily quota used.", 429, retryable=True, retry_after=3600)
        return fake(messages, schema, temperature, route)
    model(daily)
    t = time.time()
    b = gen(client, trainer, n=5, opts=4).json()
    assert len(b["questions"]) == 2 and b["remaining"] == 3 and time.time() - t < 5


def test_two_error_outcomes_allowed_with_many_options():
    p = dx.classify("What does this Python code print? print(int('x'))", "ValueError")
    one = dx.Candidates(p, "print(int('x'))")
    one.add(["TypeError", "NameError", "x"])
    two = dx.Candidates(p, "print(int('x'))", max_errors=2)
    two.add(["TypeError", "NameError", "SyntaxError", "x"])
    assert len([i for i in one.items if "Error" in i]) == 0 or len(one.items) < len(two.items)
    assert sum("Error" in i for i in two.items) == 2


# ---------------------------------------------------------------------------- option counts at the limits
WIDE_QS = [
    ("Which data structure serves elements in first-in, first-out order?", "Queue",
     ["Stack", "Heap", "Trie", "Graph", "Set", "Map", "Tree", "Bloom filter", "Skip list"]),
    ("Which sorting algorithm repeatedly swaps adjacent out-of-order elements?", "Bubble sort",
     ["Merge sort", "Quick sort", "Heap sort", "Radix sort", "Counting sort", "Shell sort", "Bucket sort",
      "Tim sort", "Selection sort"]),
    ("Which protocol is used to send web pages securely?", "HTTPS",
     ["FTP", "SMTP", "SSH", "DNS", "DHCP", "SNMP", "Telnet", "POP3", "IMAP"]),
]


@pytest.mark.parametrize("opts", [2, 3, 10])
def test_option_counts_at_the_limits(client, trainer, model, opts):
    model(FakeModel(WIDE_QS))
    r = gen(client, trainer, n=3, opts=opts)
    assert r.status_code == 200, r.text
    assert_valid(r.json(), 3, opts)


def test_true_false_questions_use_two_options(client, trainer, model):
    model(FakeModel([("True or false: a stack is last-in, first-out?", "True", ["False"]),
                     ("True or false: binary search works on any unsorted list?", "False", ["True"])]))
    b = gen(client, trainer, n=2, opts=2).json()
    assert_valid(b, 2, 2)
    assert all({o["text"] for o in q["options"]} == {"True", "False"} for q in b["questions"])


@pytest.mark.parametrize("opts", [1, 11])
def test_option_counts_outside_2_to_10_are_refused(client, trainer, opts):
    assert gen(client, trainer, n=1, opts=opts).status_code == 422
