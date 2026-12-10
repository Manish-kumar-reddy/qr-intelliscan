"""Live timed questions: trainer-chosen durations, server-side countdowns and expiry enforcement."""
import itertools

import pytest

from .conftest import login

_n = itertools.count(1)
OPTS = [{"text": "Alpha", "is_correct": True}, {"text": "Bravo"}, {"text": "Charlie"}, {"text": "Delta"}]


def make_live(client, trainer, durations=(23, 47, 73, 158), delivery="live", publish=True):
    body = {"title": f"Live quiz {next(_n)}", "delivery": delivery,
            "questions": [{"text": f"Question number {i + 1}?", "options": OPTS, "time_limit_s": d}
                          for i, d in enumerate(durations)]}
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    if publish:
        assert client.post(f"/api/assessments/{a['id']}/publish", headers=trainer).status_code == 200
    return a


@pytest.fixture(scope="module")
def students(client, admin):
    out = []
    for i in range(3):
        name = f"timer.student{i}"
        r = client.post("/api/users", headers=admin, json={"username": name, "full_name": f"Timer Student {i}",
                                                           "role": "student", "password": "Countdown-77"})
        assert r.status_code == 201, r.text
        out.append(login(client, name, "Countdown-77"))
    return out


def scan(client, h, option):
    return client.post("/api/assessments/scan", headers=h, json={"qr_payload": option["qr_url"]})


def live(client, trainer, a):
    r = client.get(f"/api/assessments/{a['id']}/live", headers=trainer)
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------------------------- durations
def test_any_custom_duration_per_question(client, trainer):
    a = make_live(client, trainer, durations=(23, 47, 73, 158), publish=False)
    assert [q["time_limit_s"] for q in a["questions"]] == [23, 47, 73, 158]   # 0:23, 0:47, 1:13, 2:38
    assert a["delivery"] == "live" and all(q["phase"] == "pending" for q in a["questions"])
    for bad in (0, -5, 6000):
        body = {"title": "Bad timer", "questions": [{"text": "Bad duration?", "options": OPTS, "time_limit_s": bad}]}
        assert client.post("/api/assessments", headers=trainer, json=body).status_code == 422
    # Default when not specified stays editable (30 s), and edits persist on draft updates.
    d = client.post("/api/assessments", headers=trainer, json={"title": "Default timer", "questions": [
        {"text": "Default duration?", "options": OPTS}]}).json()
    assert d["questions"][0]["time_limit_s"] == 30 and d["delivery"] == "self_paced"


def test_set_one_and_apply_to_all(client, trainer, freeze):
    a = make_live(client, trainer)
    q1, q2, q3, q4 = live(client, trainer, a)["questions"]
    r = client.patch(f"/api/assessments/{a['id']}/questions/{q2['id']}/duration", headers=trainer, json={"seconds": 61})
    assert r.status_code == 200 and r.json()["questions"][1]["duration_s"] == 61
    assert client.patch(f"/api/assessments/{a['id']}/questions/{q2['id']}/duration", headers=trainer,
                        json={"seconds": 6000}).status_code == 422

    freeze("2031-05-05 10:00")
    assert client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q1["id"]}).status_code == 200
    r = client.post(f"/api/assessments/{a['id']}/durations", headers=trainer, json={"seconds": 99})
    assert r.status_code == 200 and r.json()["updated"] == 3
    assert [q["duration_s"] for q in r.json()["questions"]] == [23, 99, 99, 99]  # running question keeps its timer
    # A started question's duration is fixed.
    assert client.patch(f"/api/assessments/{a['id']}/questions/{q1['id']}/duration", headers=trainer,
                        json={"seconds": 40}).status_code == 409


# --------------------------------------------------------------------------- countdown + enforcement
def test_countdown_starts_on_click_and_rejects_after_expiry(client, trainer, students, freeze):
    s0, s1, s2 = students
    a = make_live(client, trainer, durations=(23, 47))
    q1, q2 = live(client, trainer, a)["questions"]

    # Before the trainer starts it, nobody can answer.
    freeze("2031-05-05 11:00:00")
    r = scan(client, s0, q1["options"][0])
    assert r.status_code == 409 and r.json()["reason"] == "not_started"
    assert client.get("/api/assessments/scan/preview", headers=s0, params={"payload": q1["options"][0]["qr_url"]}).json()["reason"] == "not_started"

    # Start Question: server timestamps define the countdown exactly.
    t0 = freeze("2031-05-05 11:00:05")
    st = client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q1["id"]}).json()
    cur = st["questions"][0]
    assert st["running_question_id"] == q1["id"] and cur["phase"] == "running"
    assert cur["opened_at"] == "2031-05-05T05:30:05.000Z" and cur["closes_at"] == "2031-05-05T05:30:28.000Z"
    assert cur["remaining_ms"] == 23000 and st["server_now"] == "2031-05-05T05:30:05.000Z"

    # Refreshing does not reset the timer: later reads show the same deadline and less time remaining.
    freeze("2031-05-05 11:00:15.500")
    again = live(client, trainer, a)["questions"][0]
    assert again["closes_at"] == cur["closes_at"] and again["remaining_ms"] == 12500
    me = client.get(f"/api/assessments/{a['id']}/me", headers=s1).json()
    assert me["live"]["current"]["closes_at"] == cur["closes_at"] and me["live"]["current"]["remaining_ms"] == 12500
    prev = client.get("/api/assessments/scan/preview", headers=s1, params={"payload": q1["options"][1]["qr_url"]}).json()
    assert prev["timing"]["closes_at"] == cur["closes_at"] and "is_correct" not in str(prev)
    # Starting it again is refused (no accidental restart).
    assert client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q1["id"]}).status_code == 409

    # Answers inside the window are accepted; the second question is still closed.
    assert scan(client, s0, q1["options"][0]).status_code == 200
    assert scan(client, s0, q2["options"][0]).json()["reason"] == "not_started"
    freeze("2031-05-05 11:00:27.999")
    assert scan(client, s1, q1["options"][1]).status_code == 200

    # At 00:00 the question closes automatically — the exact deadline is already too late.
    freeze("2031-05-05 11:00:28")
    late = scan(client, s2, q1["options"][2])
    assert late.status_code == 409 and late.json()["reason"] == "time_up"
    assert client.get("/api/assessments/scan/preview", headers=s2, params={"payload": q1["options"][2]["qr_url"]}).json()["reason"] == "time_up"
    state = live(client, trainer, a)
    assert state["questions"][0]["phase"] == "ended" and state["running_question_id"] is None
    assert state["next_pending_id"] == q2["id"]

    # Live response counts and participation.
    q1_live = state["questions"][0]
    assert q1_live["responses"] == 2 and {o["letter"]: o["count"] for o in q1_live["options"]} == {"A": 1, "B": 1, "C": 0, "D": 0}
    assert q1_live["participation_pct"] == round(100 * 2 / state["enrolled"], 1)

    # Next question with its own duration.
    freeze("2031-05-05 11:01:00")
    nxt = client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q2["id"], "seconds": 13}).json()
    assert nxt["questions"][1]["closes_at"] == "2031-05-05T05:31:13.000Z" and nxt["questions"][1]["duration_s"] == 13
    assert scan(client, s2, q2["options"][3]).status_code == 200
    freeze("2031-05-05 11:01:14")
    assert scan(client, s1, q2["options"][0]).json()["reason"] == "time_up"
    # Submissions record the server receive time, never a client-supplied time.
    mine = client.get(f"/api/assessments/{a['id']}/me", headers=s2).json()
    assert [q["your_answer"]["submitted_at"] for q in mine["questions"] if q["your_answer"]] == ["2031-05-05T05:31:00Z"]


def test_one_question_at_a_time_stop_and_reset(client, trainer, students, freeze):
    a = make_live(client, trainer, durations=(120, 120, 120))
    q1, q2, q3 = live(client, trainer, a)["questions"]
    freeze("2031-05-06 09:00")
    client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q1["id"]})
    busy = client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q2["id"]})
    assert busy.status_code == 409 and busy.json()["reason"] == "question_running"
    # End early -> closed immediately.
    freeze("2031-05-06 09:00:30")
    stopped = client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer).json()
    assert stopped["questions"][0]["phase"] == "ended" and stopped["questions"][0]["closes_at"] == "2031-05-06T03:30:30.000Z"
    assert scan(client, students[0], q1["options"][0]).json()["reason"] == "time_up"
    assert client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer).status_code == 409
    # A question started by mistake (no answers yet) can be reset; one with answers cannot.
    client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q2["id"]})
    r = client.post(f"/api/assessments/{a['id']}/live/reset", headers=trainer, json={"question_id": q2["id"]})
    assert r.status_code == 200 and r.json()["questions"][1]["phase"] == "pending"
    client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q3["id"]})
    assert scan(client, students[0], q3["options"][0]).status_code == 200
    client.post(f"/api/assessments/{a['id']}/live/stop", headers=trainer)
    assert client.post(f"/api/assessments/{a['id']}/live/reset", headers=trainer, json={"question_id": q3["id"]}).json()["reason"] == "has_answers"


def test_self_paced_unchanged_until_trainer_starts_live(client, trainer, students, freeze):
    a = make_live(client, trainer, durations=(30, 30), delivery="self_paced")
    q1, q2 = live(client, trainer, a)["questions"]
    freeze("2031-05-07 10:00")
    assert scan(client, students[0], q2["options"][0]).status_code == 200     # self-paced: any question, no timer
    # Starting a question switches the assessment to live; un-started questions then wait for the trainer.
    st = client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer, json={"question_id": q1["id"]}).json()
    assert st["delivery"] == "live"
    r = scan(client, students[1], q2["options"][0])
    assert r.status_code == 409 and r.json()["reason"] == "not_started"
    assert scan(client, students[1], q1["options"][0]).status_code == 200


def test_guards_and_permissions(client, trainer, admin, student, employee, freeze):
    draft = make_live(client, trainer, publish=False)
    r = client.post(f"/api/assessments/{draft['id']}/live/start", headers=trainer, json={"question_id": draft["questions"][0]["id"]})
    assert r.status_code == 409 and "Publish" in r.json()["detail"]
    a = make_live(client, trainer)
    q1 = a["questions"][0]
    for h in (student, employee):
        assert client.post(f"/api/assessments/{a['id']}/live/start", headers=h, json={"question_id": q1["id"]}).status_code == 403
        assert client.get(f"/api/assessments/{a['id']}/live", headers=h).status_code == 403
    client.post("/api/users", headers=admin, json={"username": "other.trainer.t", "full_name": "Other Trainer",
                                                   "role": "trainer", "password": "Different-55"})
    other = login(client, "other.trainer.t", "Different-55")
    assert client.post(f"/api/assessments/{a['id']}/live/start", headers=other, json={"question_id": q1["id"]}).status_code == 403
    # Admin can run any assessment.
    freeze("2031-05-08 10:00")
    assert client.post(f"/api/assessments/{a['id']}/live/start", headers=admin, json={"question_id": q1["id"]}).status_code == 200
    # Closing the assessment stops everything.
    client.post(f"/api/assessments/{a['id']}/close", headers=trainer)
    assert client.post(f"/api/assessments/{a['id']}/live/start", headers=trainer,
                       json={"question_id": a["questions"][1]["id"]}).status_code == 409
