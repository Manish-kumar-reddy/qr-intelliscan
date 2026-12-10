"""Automatic timed assessments: questions open and close on their own from server timestamps."""
import itertools

import pytest

from .conftest import login

_n = itertools.count(1)
OPTS = [{"text": "Alpha", "is_correct": True}, {"text": "Bravo"}, {"text": "Charlie"}, {"text": "Delta"}]


def make_timed(client, trainer, durations=(23, 40, 73), starts_at=None, ends_at=None, publish=True):
    body = {"title": f"Timed quiz {next(_n)}", "delivery": "timed", "starts_at": starts_at, "ends_at": ends_at,
            "questions": [{"text": f"Timed question {i + 1}?", "options": OPTS, "time_limit_s": d}
                          for i, d in enumerate(durations)]}
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    if publish:
        r = client.post(f"/api/assessments/{a['id']}/publish", headers=trainer)
        assert r.status_code == 200, r.text
    return a


@pytest.fixture(scope="module")
def pupils(client, admin):
    out = []
    for i in range(2):
        name = f"auto.pupil{i}"
        client.post("/api/users", headers=admin, json={"username": name, "full_name": f"Auto Pupil {i}",
                                                       "role": "student", "password": "Auto-timer-55"})
        out.append(login(client, name, "Auto-timer-55"))
    return out


def scan(client, h, option):
    return client.post("/api/assessments/scan", headers=h, json={"qr_payload": option["qr_url"]})


def me(client, h, a):
    return client.get(f"/api/assessments/{a['id']}/me", headers=h).json()



def test_publish_opens_q1_then_each_question_follows_automatically(client, trainer, pupils, freeze):
    s0, s1 = pupils
    freeze("2031-06-01 10:00:00")                     # 04:30:00Z
    a = make_timed(client, trainer)
    q1, q2, q3 = a["questions"]

    # 1. Publishing starts the assessment: question 1 is open with a 23 s countdown - no Run Live needed.
    m = me(client, s0, a)
    assert m["state"] == "active" and m["live"]["auto"] is True
    cur = m["live"]["current"]
    assert cur["number"] == 1 and cur["opened_at"] == "2031-06-01T04:30:00.000Z" and cur["closes_at"] == "2031-06-01T04:30:23.000Z"
    assert m["live"]["next"] == {"number": 2, "duration_s": 40, "opens_at": "2031-06-01T04:30:23.000Z"}
    # Only the active question is revealed to students.
    assert [q["text"] for q in m["questions"]] == ["Timed question 1?", None, None]
    assert [q["status"] for q in m["questions"]] == ["active", "upcoming", "upcoming"]

    freeze("2031-06-01 10:00:10")
    assert scan(client, s0, q1["options"][0]).status_code == 200
    r = scan(client, s1, q2["options"][0])                         # upcoming question's QR is not valid yet
    assert r.status_code == 409 and r.json()["reason"] == "not_started"

    # 2-4. At 00:00 question 1 closes, its QR codes stop working and question 2 opens with 40 s.
    freeze("2031-06-01 10:00:23")
    r = scan(client, s1, q1["options"][1])
    assert r.status_code == 409 and r.json()["reason"] == "time_up"
    cur = me(client, s1, a)["live"]["current"]
    assert cur["number"] == 2 and cur["opened_at"] == "2031-06-01T04:30:23.000Z" and cur["closes_at"] == "2031-06-01T04:31:03.000Z"
    assert scan(client, s1, q2["options"][2]).status_code == 200
    statuses = [q["status"] for q in me(client, s1, a)["questions"]]
    assert statuses == ["timed_out", "submitted", "upcoming"]

    # 5. Question 3 opens at exactly 10:01:03 for 1:13.
    freeze("2031-06-01 10:01:30")
    cur = me(client, s0, a)["live"]["current"]
    assert cur["number"] == 3 and cur["opened_at"] == "2031-06-01T04:31:03.000Z" and cur["closes_at"] == "2031-06-01T04:32:16.000Z"

    # 6. After the last question expires the whole assessment closes by itself.
    freeze("2031-06-01 10:02:16")
    m = me(client, s0, a)
    assert m["state"] == "ended" and m["live"]["completed"] is True and m["live"]["current"] is None
    assert [q["status"] for q in m["questions"]] == ["submitted", "timed_out", "timed_out"]
    assert m["ends_at"] == "2031-06-01T04:32:16Z"
    r = scan(client, s0, q3["options"][0])
    assert r.status_code == 409 and ("ended" in str(r.json()["detail"]) or "Time is up for question 3" in str(r.json()["detail"]))
    # Correct answers stay hidden until the trainer releases results.
    assert "correct_answer" not in str(m) and m["score"] is None


def test_progression_continues_with_nobody_watching(client, trainer, pupils, freeze):
    """No request at all for 3 minutes (trainer closed the browser): the chain is still exact."""
    freeze("2031-06-02 09:00:00")
    a = make_timed(client, trainer, durations=(23, 40, 73))
    freeze("2031-06-02 09:03:00")
    live = client.get(f"/api/assessments/{a['id']}/live", headers=trainer).json()
    assert [q["opened_at"] for q in live["questions"]] == [
        "2031-06-02T03:30:00.000Z", "2031-06-02T03:30:23.000Z", "2031-06-02T03:31:03.000Z"]
    assert [q["closes_at"] for q in live["questions"]] == [
        "2031-06-02T03:30:23.000Z", "2031-06-02T03:31:03.000Z", "2031-06-02T03:32:16.000Z"]
    assert live["state"] == "ended" and live["status"] == "closed"


def test_background_ticker_advances_without_any_request(client, trainer, freeze):
    from app.database import SessionLocal
    from app.models import Assessment
    from app.routers.assessments import advance_due

    freeze("2031-06-03 09:00:00")
    a = make_timed(client, trainer, durations=(5, 5))
    at = freeze("2031-06-03 09:00:12")
    with SessionLocal() as db:
        assert advance_due(db, at) >= 1
    with SessionLocal() as db:
        row = db.get(Assessment, a["id"])
        assert row.status == "closed" and all(q.closes_at for q in row.questions)
        assert row.questions[1].opened_at == row.questions[0].closes_at


def test_scheduled_assessment_starts_itself_at_its_start_time(client, trainer, pupils, freeze):
    freeze("2031-06-04 08:00:00")
    a = make_timed(client, trainer, durations=(30, 30), starts_at="2031-06-04T09:00", ends_at=None)
    freeze("2031-06-04 08:59:59")
    m = me(client, pupils[0], a)
    assert m["state"] == "scheduled" and m["live"]["current"] is None
    assert scan(client, pupils[0], a["questions"][0]["options"][0]).status_code == 409
    freeze("2031-06-04 09:00:10")
    cur = me(client, pupils[0], a)["live"]["current"]
    assert cur["number"] == 1 and cur["opened_at"] == "2031-06-04T03:30:00.000Z" and cur["remaining_ms"] == 20000
    assert scan(client, pupils[0], a["questions"][0]["options"][0]).status_code == 200


def test_trainer_can_close_early_and_adjust_remaining_time(client, trainer, pupils, freeze):
    freeze("2031-06-05 10:00:00")
    a = make_timed(client, trainer, durations=(60, 40, 30))
    aid = a["id"]
    # +30 s on question 1 -> closes at 01:30 and its full duration becomes 90 s.
    freeze("2031-06-05 10:00:20")
    r = client.post(f"/api/assessments/{aid}/live/adjust", headers=trainer, json={"add_seconds": 30}).json()
    assert r["questions"][0]["closes_at"] == "2031-06-05T04:31:30.000Z" and r["questions"][0]["duration_s"] == 90
    # Set remaining to exactly 15 s.
    r = client.post(f"/api/assessments/{aid}/live/adjust", headers=trainer, json={"remaining_s": 15}).json()
    assert r["questions"][0]["remaining_ms"] == 15000
    # Removing more time than is left leaves one second, never a negative timer.
    r = client.post(f"/api/assessments/{aid}/live/adjust", headers=trainer, json={"add_seconds": -600}).json()
    assert r["questions"][0]["remaining_ms"] == 1000
    # Close early: question 2 opens immediately with its own 40 s.
    freeze("2031-06-05 10:00:20.500")
    r = client.post(f"/api/assessments/{aid}/live/stop", headers=trainer).json()
    q2 = r["questions"][1]
    assert q2["phase"] == "running" and q2["opened_at"] == "2031-06-05T04:30:20.500Z" and q2["remaining_ms"] == 40000
    assert scan(client, pupils[0], a["questions"][0]["options"][0]).json()["reason"] == "time_up"
    # Manual start/reset are not used in automatic mode; durations of upcoming questions can still be changed.
    assert client.post(f"/api/assessments/{aid}/live/start", headers=trainer,
                       json={"question_id": a["questions"][2]["id"]}).json()["reason"] == "automatic"
    assert client.post(f"/api/assessments/{aid}/live/reset", headers=trainer,
                       json={"question_id": a["questions"][0]["id"]}).json()["reason"] == "automatic"
    r = client.patch(f"/api/assessments/{aid}/questions/{a['questions'][2]['id']}/duration", headers=trainer,
                     json={"seconds": 47})
    assert r.status_code == 200
    freeze("2031-06-05 10:01:00.500")
    cur = me(client, pupils[0], a)["live"]["current"]
    assert cur["number"] == 3 and cur["duration_s"] == 47
    # Students and other trainers cannot adjust time.
    assert client.post(f"/api/assessments/{aid}/live/adjust", headers=pupils[0], json={"add_seconds": 5}).status_code == 403


def test_closing_the_assessment_stops_the_running_question(client, trainer, pupils, freeze):
    freeze("2031-06-06 10:00:00")
    a = make_timed(client, trainer, durations=(60, 60))
    freeze("2031-06-06 10:00:05")
    client.post(f"/api/assessments/{a['id']}/close", headers=trainer)
    live = client.get(f"/api/assessments/{a['id']}/live", headers=trainer).json()
    assert live["questions"][0]["closes_at"] == "2031-06-06T04:30:05.000Z" and live["questions"][1]["phase"] == "pending"
    assert scan(client, pupils[0], a["questions"][0]["options"][0]).status_code == 409


def test_end_time_caps_the_chain(client, trainer, freeze):
    freeze("2031-06-07 10:00:00")
    a = make_timed(client, trainer, durations=(30, 30, 30), starts_at="2031-06-07T10:00", ends_at="2031-06-07T10:00:45")
    freeze("2031-06-07 10:01:00")
    live = client.get(f"/api/assessments/{a['id']}/live", headers=trainer).json()
    assert [q["phase"] for q in live["questions"]] == ["ended", "ended", "pending"]
    assert live["questions"][1]["closes_at"] == "2031-06-07T04:30:45.000Z"     # cut at the end time


def test_switching_a_running_assessment_to_automatic_starts_from_now(client, trainer, freeze):
    freeze("2031-06-08 09:00:00")
    body = {"title": "Switch to auto", "questions": [{"text": "Switch q1?", "options": OPTS, "time_limit_s": 30},
                                                      {"text": "Switch q2?", "options": OPTS, "time_limit_s": 30}]}
    a = client.post("/api/assessments", headers=trainer, json=body).json()
    client.post(f"/api/assessments/{a['id']}/publish", headers=trainer)
    freeze("2031-06-08 11:00:00")                    # two hours later, still self-paced
    r = client.patch(f"/api/assessments/{a['id']}/delivery", headers=trainer, json={"delivery": "timed"}).json()
    assert r["questions"][0]["phase"] == "running" and r["questions"][0]["opened_at"] == "2031-06-08T05:30:00.000Z"


def test_self_paced_and_trainer_paced_are_untouched(client, trainer, freeze):
    from app.database import SessionLocal
    from app.routers.assessments import advance_due
    freeze("2031-06-09 09:00:00")
    body = {"title": "Self paced stays", "questions": [{"text": "Self q1?", "options": OPTS, "time_limit_s": 5}]}
    sp = client.post("/api/assessments", headers=trainer, json=body).json()
    client.post(f"/api/assessments/{sp['id']}/publish", headers=trainer)
    lv = client.post("/api/assessments", headers=trainer, json={**body, "title": "Trainer paced", "delivery": "live"}).json()
    client.post(f"/api/assessments/{lv['id']}/publish", headers=trainer)
    at = freeze("2031-06-09 10:00:00")
    with SessionLocal() as db:
        advance_due(db, at)
    for x in (sp, lv):
        q = client.get(f"/api/assessments/{x['id']}", headers=trainer).json()
        assert q["state"] == "active" and q["questions"][0]["phase"] == "pending"


def test_up_to_ten_answer_options(client, trainer):
    opts = lambda n: [{"text": f"Option {i}", "is_correct": i == 0} for i in range(n)]  # noqa: E731
    ok = client.post("/api/assessments", headers=trainer, json={"title": "Ten options", "questions": [
        {"text": "Pick one of ten?", "options": opts(10)}]})
    assert ok.status_code == 201 and [o["letter"] for o in ok.json()["questions"][0]["options"]][-1] == "J"
    too_many = client.post("/api/assessments", headers=trainer, json={"title": "Eleven options", "questions": [
        {"text": "Pick one of eleven?", "options": opts(11)}]})
    assert too_many.status_code == 422
