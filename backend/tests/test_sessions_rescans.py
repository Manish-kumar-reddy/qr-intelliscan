"""Assessment lifecycle actions, reusable sessions, participants and authorised (single-use) rescans."""
import itertools

import pytest

from .conftest import login

_n = itertools.count(1)
OPTS = [{"text": "Alpha", "is_correct": True}, {"text": "Bravo"}, {"text": "Charlie"}, {"text": "Delta"}]


def make(client, h, delivery="live", n=2, publish=True, seconds=30):
    body = {"title": f"Session quiz {next(_n)}", "delivery": delivery,
            "questions": [{"text": f"Session question {i + 1}?", "options": OPTS, "time_limit_s": seconds}
                          for i in range(n)]}
    r = client.post("/api/assessments", headers=h, json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    if publish:
        r = client.post(f"/api/assessments/{a['id']}/publish", headers=h)
        assert r.status_code == 200, r.text
        a = r.json()
    return a


def detail(client, h, aid):
    r = client.get(f"/api/assessments/{aid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def scan(client, h, option):
    return client.post("/api/assessments/scan", headers=h, json={"qr_payload": option["qr_url"]})


def start(client, h, aid, qid):
    r = client.post(f"/api/assessments/{aid}/live/start", headers=h, json={"question_id": qid})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def pupils(client, admin):
    """Three interns with profiles in two classes (batches)."""
    from app.database import SessionLocal
    from app.models import InternProfile, User
    out = []
    for i, batch in enumerate(["Class A", "Class A", "Class B"]):
        name = f"session.intern{i}"
        r = client.post("/api/users", headers=admin, json={"username": name, "full_name": f"Session Intern {i}",
                                                           "role": "intern", "password": "Sessions-2027"})
        assert r.status_code == 201, r.text
        uid = r.json()["id"]
        with SessionLocal() as db:
            db.add(InternProfile(user_id=uid, intern_code=f"SES-{i:03d}", full_name=f"Session Intern {i}",
                                  program="B.Tech", batch=batch))
            db.commit()
            assert db.get(User, uid).role == "intern"
        out.append({"id": uid, "h": login(client, name, "Sessions-2027")})
    return out


@pytest.fixture(scope="module")
def other_trainer(client, admin):
    r = client.post("/api/users", headers=admin, json={"username": "other.trainer", "full_name": "Other Trainer",
                                                       "role": "trainer", "password": "Other-Trainer-9"})
    assert r.status_code == 201, r.text
    return login(client, "other.trainer", "Other-Trainer-9")


# --------------------------------------------------------------------------- lifecycle
def test_live_lifecycle_actions_and_auto_close(client, trainer, pupils, freeze):
    freeze("2031-07-01 10:00:00")
    a = make(client, trainer, n=2)
    assert "run_live" in a["actions"] and "close" in a["actions"] and "run_again" not in a["actions"]
    q1, q2 = a["questions"]
    start(client, trainer, a["id"], q1["id"])
    d = detail(client, trainer, a["id"])
    assert "resume_live" in d["actions"] and "run_live" not in d["actions"]
    assert d["live_progress"] == {"total": 2, "started": 1, "ended": 0, "running": 1}
    freeze("2031-07-01 10:00:40")                                      # Q1 expired by itself
    start(client, trainer, a["id"], q2["id"])
    r = client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer)       # End now on the last question
    assert r.status_code == 200 and r.json()["state"] == "ended"
    d = detail(client, trainer, a["id"])
    assert d["state"] == "ended" and d["status"] == "closed"           # never stuck as "Live" with 2/2 done
    assert "run_again" in d["actions"] and "run_live" not in d["actions"] and "resume_live" not in d["actions"]


def test_ended_self_paced_does_not_offer_run_live(client, trainer):
    a = make(client, trainer, delivery="self_paced", n=1)
    assert "run_live" in a["actions"]
    r = client.post(f"/api/assessments/{a['id']}/close", headers=trainer)
    assert r.status_code == 200
    acts = r.json()["actions"]
    assert "run_live" not in acts and "run_again" in acts


def test_end_now_and_adjustments_use_server_time(client, trainer, pupils, freeze):
    freeze("2031-07-02 10:00:00")
    a = make(client, trainer, n=2, seconds=60)
    q1 = a["questions"][0]
    start(client, trainer, a["id"], q1["id"])
    freeze("2031-07-02 10:00:10")
    r = client.post(f"/api/assessments/{a['id']}/live/adjust", headers=trainer, json={"add_seconds": 15})
    assert r.json()["questions"][0]["remaining_ms"] == 65000
    r = client.post(f"/api/assessments/{a['id']}/live/adjust", headers=trainer, json={"add_seconds": -15})
    assert r.json()["questions"][0]["remaining_ms"] == 50000
    r = client.post(f"/api/assessments/{a['id']}/live/adjust", headers=trainer, json={"add_seconds": 60})
    assert r.json()["questions"][0]["remaining_ms"] == 110000
    freeze("2031-07-02 10:00:20")
    r = client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer)
    assert r.status_code == 200 and r.json()["questions"][0]["phase"] == "ended"
    assert r.json()["next_pending_id"] == a["questions"][1]["id"]       # the trainer can go on to question 2
    assert client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer).json()["reason"] == "nothing_running"
    late = scan(client, pupils[0]["h"], q1["options"][0])
    assert late.status_code == 409 and late.json()["reason"] == "time_up"


# --------------------------------------------------------------------------- sessions
def test_run_again_creates_an_independent_session(client, trainer, pupils, freeze):
    freeze("2031-07-03 09:00:00")
    s1 = make(client, trainer, delivery="self_paced", n=2)
    old_opt = s1["questions"][0]["options"][1]
    assert scan(client, pupils[0]["h"], old_opt).status_code == 200
    client.post(f"/api/assessments/{s1['id']}/close", headers=trainer)
    r = client.post(f"/api/assessments/{s1['id']}/run-again", headers=trainer,
                    json={"label": "Class B retake", "audience": {"mode": "batches", "values": ["Class B"]}})
    assert r.status_code == 201, r.text
    s2 = r.json()
    assert s2["id"] != s1["id"] and s2["session_no"] == 2 and s2["series_id"] == s1["id"]
    assert s2["state"] == "active" and s2["session_label"] == "Class B retake"
    assert [q["text"] for q in s2["questions"]] == [q["text"] for q in s1["questions"]]
    old_tokens = {o["qr_token"] for q in s1["questions"] for o in q["options"]}
    assert not old_tokens & {o["qr_token"] for q in s2["questions"] for o in q["options"]}   # session-specific QR codes
    # Old QR codes cannot submit into the new session.
    r = scan(client, pupils[2]["h"], s1["questions"][1]["options"][0])
    assert r.status_code == 409 and r.json()["reason"] == "old_session"
    # Participants: Class B only.
    assert scan(client, pupils[0]["h"], s2["questions"][0]["options"][0]).json()["reason"] == "not_participant"
    assert scan(client, pupils[2]["h"], s2["questions"][0]["options"][0]).status_code == 200
    mine = client.get("/api/assessments", headers=pupils[0]["h"]).json()
    assert s1["id"] in {x["id"] for x in mine} and s2["id"] not in {x["id"] for x in mine}
    # Independent results; history keeps both sessions.
    r1 = client.get(f"/api/assessments/{s1['id']}/results", headers=trainer).json()
    r2 = client.get(f"/api/assessments/{s2['id']}/results", headers=trainer).json()
    assert r1["submissions"] == 1 and r2["submissions"] == 1 and r2["total_interns"] == 1
    hist = client.get(f"/api/assessments/{s2['id']}/sessions", headers=trainer).json()
    assert [x["session_no"] for x in hist["sessions"]] == [1, 2]
    assert hist["sessions"][0]["submissions"] == 1 and hist["sessions"][1]["audience_summary"] == "Class: Class B"
    # The same intern may take a later session of the same assessment.
    s3 = client.post(f"/api/assessments/{s2['id']}/run-again", headers=trainer, json={"audience": {"mode": "all"}}).json()
    assert s3["session_no"] == 3
    assert scan(client, pupils[0]["h"], s3["questions"][0]["options"][0]).status_code == 200
    # Session-specific CSV export.
    csv = client.get(f"/api/assessments/{s3['id']}/results.csv", headers=trainer)
    assert csv.status_code == 200 and "Session Intern 0" in csv.text and "Session Intern 2" not in csv.text


def test_duplicate_is_an_editable_independent_draft(client, trainer):
    src = make(client, trainer, n=1)
    r = client.post(f"/api/assessments/{src['id']}/duplicate", headers=trainer, json={})
    assert r.status_code == 201
    d = r.json()
    assert d["status"] == "draft" and d["series_id"] == d["id"] and d["title"].endswith("(copy)")
    body = {"title": "Edited copy", "questions": [{"text": "A brand new question?", "options": OPTS}]}
    assert client.put(f"/api/assessments/{d['id']}", headers=trainer, json=body).status_code == 200
    assert detail(client, trainer, src["id"])["questions"][0]["text"] == "Session question 1?"   # original untouched


def test_other_trainers_cannot_manage_sessions_or_rescans(client, trainer, other_trainer, pupils):
    a = make(client, trainer, n=1, delivery="self_paced")
    assert client.post(f"/api/assessments/{a['id']}/run-again", headers=other_trainer, json={}).status_code == 403
    assert client.get(f"/api/assessments/{a['id']}/sessions", headers=other_trainer).status_code == 403
    r = client.post("/api/rescans/grant", headers=other_trainer, json={"assessment_id": a["id"], "question_id":
                                                                        a["questions"][0]["id"], "intern_id": pupils[0]["id"]})
    assert r.status_code == 403


# --------------------------------------------------------------------------- rescans
def test_rescan_request_approval_and_single_use(client, trainer, admin, other_trainer, pupils, freeze):
    freeze("2031-07-04 10:00:00")
    a = make(client, trainer, n=1, seconds=120)
    q = a["questions"][0]
    start(client, trainer, a["id"], q["id"])
    p0, p1 = pupils[0], pupils[1]
    # Nothing to rescan before answering.
    r = client.post("/api/rescans", headers=p0["h"], json={"question_id": q["id"], "reason": "I scanned the wrong one"})
    assert r.status_code == 409 and r.json()["reason"] == "not_answered"
    assert scan(client, p0["h"], q["options"][1]).status_code == 200                       # wrong answer B
    dup = scan(client, p0["h"], q["options"][0])
    assert dup.status_code == 409 and dup.json()["reason"] == "duplicate"                  # no unrestricted rescan
    r = client.post("/api/rescans", headers=p0["h"], json={"question_id": q["id"], "reason": "Another code was in view"})
    assert r.status_code == 201 and r.json()["status"] == "pending" and r.json()["original"]["letter"] == "B"
    gid = r.json()["id"]
    again = client.post("/api/rescans", headers=p0["h"], json={"question_id": q["id"], "reason": "Please, again"})
    assert again.status_code == 409 and again.json()["reason"] == "duplicate_request"      # no duplicate pending
    assert scan(client, p0["h"], q["options"][0]).status_code == 409                        # pending is not approval
    # Only the assessment's own trainer (or an admin) decides; interns cannot.
    assert client.post(f"/api/rescans/{gid}/decide", headers=other_trainer, json={"approve": True}).status_code == 403
    assert client.post(f"/api/rescans/{gid}/decide", headers=p0["h"], json={"approve": True}).status_code == 403
    queue = client.get("/api/rescans", headers=trainer, params={"status": "pending"}).json()
    item = next(x for x in queue if x["id"] == gid)
    assert item["intern"]["intern_code"] == "SES-000" and item["question"]["number"] == 1
    assert item["reason"] == "Another code was in view" and item["original"]["letter"] == "B"
    r = client.post(f"/api/rescans/{gid}/decide", headers=trainer, json={"approve": True})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["window_until"] is None
    prev = client.get("/api/assessments/scan/preview", headers=p0["h"], params={"payload": q["options"][0]["qr_url"]}).json()
    assert prev["rescan"]["id"] == gid and prev["already_answered"]["letter"] == "B" and "is_correct" not in str(prev)
    r = scan(client, p0["h"], q["options"][0])                                              # the one extra answer: A
    assert r.status_code == 200 and r.json()["replaced"] is True
    assert scan(client, p0["h"], q["options"][2]).json()["reason"] == "duplicate"         # permission consumed
    hist = client.get("/api/rescans/mine", headers=p0["h"]).json()
    g = next(x for x in hist if x["id"] == gid)
    assert g["status"] == "used" and g["original"]["letter"] == "B" and g["replacement"]["letter"] == "A"
    assert g["decided_by"] == "Trainer" or g["decided_by"]
    res = client.get(f"/api/assessments/{a['id']}/results", headers=trainer).json()
    assert res["submissions"] == 1 and res["correct"] == 1                                 # latest answer, no double count
    # Rejection.
    assert scan(client, p1["h"], q["options"][2]).status_code == 200
    gid2 = client.post("/api/rescans", headers=p1["h"], json={"question_id": q["id"], "reason": "Wrong code"}).json()["id"]
    r = client.post(f"/api/rescans/{gid2}/decide", headers=admin, json={"approve": False, "note": "Answer stands"})
    assert r.json()["status"] == "rejected"
    assert scan(client, p1["h"], q["options"][0]).json()["reason"] == "duplicate"


def test_individual_window_after_question_closed_and_expiry(client, trainer, pupils, freeze):
    freeze("2031-07-05 10:00:00")
    a = make(client, trainer, n=2, seconds=30)
    q1 = a["questions"][0]
    start(client, trainer, a["id"], q1["id"])
    assert scan(client, pupils[0]["h"], q1["options"][3]).status_code == 200
    freeze("2031-07-05 10:01:00")                                                          # Q1 closed for everyone
    r = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": a["id"], "question_id": q1["id"],
                                                                  "intern_id": pupils[0]["id"], "window_s": 60})
    assert r.status_code == 201 and r.json()["status"] == "approved" and r.json()["window_remaining_s"] == 60
    dup = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": a["id"], "question_id": q1["id"],
                                                                    "intern_id": pupils[0]["id"]})
    assert dup.status_code == 409                                                          # database-unique open grant
    assert scan(client, pupils[1]["h"], q1["options"][0]).json()["reason"] == "time_up"  # not reopened for others
    prev = client.get("/api/assessments/scan/preview", headers=pupils[0]["h"], params={"payload": q1["options"][0]["qr_url"]})
    assert prev.status_code == 200 and prev.json()["timing"]["individual"] is True, prev.text
    freeze("2031-07-05 10:01:30")
    assert scan(client, pupils[0]["h"], q1["options"][0]).status_code == 200              # inside the window
    # Missed-question grant that expires unused.
    q2 = a["questions"][1]
    r = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": a["id"], "question_id": q2["id"],
                                                                  "intern_id": pupils[1]["id"], "window_s": 30})
    assert r.status_code == 201
    freeze("2031-07-05 10:03:00")
    late = scan(client, pupils[1]["h"], q2["options"][0])
    assert late.status_code == 409
    mine = client.get("/api/rescans/mine", headers=pupils[1]["h"]).json()
    assert next(x for x in mine if x["question"]["id"] == q2["id"])["status"] == "expired"


def test_no_rescans_after_results_are_released(client, trainer, pupils):
    a = make(client, trainer, n=1, delivery="self_paced")
    q = a["questions"][0]
    assert scan(client, pupils[2]["h"], q["options"][1]).status_code == 200
    gid = client.post("/api/rescans", headers=pupils[2]["h"], json={"question_id": q["id"], "reason": "Mistake, sorry"}).json()["id"]
    client.post(f"/api/assessments/{a['id']}/release", headers=trainer, params={"released": True})
    assert client.post(f"/api/rescans/{gid}/decide", headers=trainer, json={"approve": True}).status_code == 409
    r = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": a["id"], "question_id": q["id"],
                                                                  "intern_id": pupils[2]["id"]})
    assert r.status_code == 409
    r = client.post("/api/rescans", headers=pupils[2]["h"], json={"question_id": q["id"], "reason": "Try again please"})
    assert r.status_code == 409 and r.json()["reason"] == "released"


def test_grant_is_consumed_only_once_even_when_used_concurrently(client, trainer, pupils):
    from datetime import timedelta

    from app.database import SessionLocal
    from app.models import AnswerOption, RescanGrant
    from app.services import assessment_sessions as sess
    from app.utils import now_utc
    a = make(client, trainer, n=1, delivery="self_paced")
    q = a["questions"][0]
    assert scan(client, pupils[1]["h"], q["options"][1]).status_code == 200
    gid = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": a["id"], "question_id": q["id"],
                                                                    "intern_id": pupils[1]["id"]}).json()["id"]
    with SessionLocal() as s1, SessionLocal() as s2:
        g1, g2 = s1.get(RescanGrant, gid), s2.get(RescanGrant, gid)
        o1, o2 = s1.get(AnswerOption, q["options"][0]["id"]), s2.get(AnswerOption, q["options"][2]["id"])
        assert sess.consume(s1, g1, o1, now_utc()) is True
        s1.commit()
        assert sess.consume(s2, g2, o2, now_utc() + timedelta(seconds=1)) is False


# --------------------------------------------------------------------------- AI-free arithmetic distractors
@pytest.mark.parametrize("n", [2, 4, 10])
def test_simple_arithmetic_options_are_computed_locally(client, trainer, monkeypatch, n):
    from app.routers import assessments as ar

    def boom(*a, **k):
        raise AssertionError("no external AI call for simple arithmetic")
    monkeypatch.setattr(ar, "generate_structured", boom)
    r = client.post("/api/assessments/ai/distractors", headers=trainer,
                    json={"question": "1+1", "correct_answer": "2", "num_options": n})
    assert r.status_code == 200, r.text
    d = r.json()
    texts = [o["text"] for o in d["options"]]
    assert len(texts) == n and len(set(texts)) == n and "2" in texts
    assert [o["text"] for o in d["options"] if o["is_correct"]] == ["2"]
    assert d["provider"] == "local"


def test_ai_outage_falls_back_to_rules_for_numeric_answers(client, trainer, monkeypatch):
    from app.routers import assessments as ar
    from app.services.ai import AIError

    def overloaded(*a, **k):
        raise AIError("No AI model could answer. gemini-x is overloaded (HTTP 503).", 503, retryable=True)
    monkeypatch.setattr(ar, "generate_structured", overloaded)
    r = client.post("/api/assessments/ai/distractors", headers=trainer,
                    json={"question": "How many bits are in one byte?", "correct_answer": "8", "num_options": 4})
    assert r.status_code == 200 and r.json()["provider"] == "local" and "AI unavailable" in r.json()["note"]
    r = client.post("/api/assessments/ai/distractors", headers=trainer,
                    json={"question": "Who wrote Hamlet?", "correct_answer": "Shakespeare", "num_options": 4})
    assert r.status_code == 503 and "overloaded" in r.json()["detail"]          # no invented fallback for prose
