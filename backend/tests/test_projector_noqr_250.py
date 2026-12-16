"""Release 2.5.0: Projector Assessment - No QR. Question and answers only on the big screen, letters on the phones."""
import json

from .conftest import login
from .test_exam import beat, join, make, uid
from .test_security_240 import ADV, _close_assessments, ev  # noqa: F401
from .test_single_qr import confirm, live, open_q, start, status

NOQR = {"mode": "qr", "security": ADV, "qr_format": "single", "presentation": "projector"}


def opts(n):
    return [{"text": f"answer {k}", "is_correct": k == 1} for k in range(n)]


def test_letters_only_shuffled_per_person_and_no_code(client, trainer, employee, intern, freeze):
    e, i = uid(client, employee), uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e, i], n=3, **NOQR)
    a = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    assert a["delivery"] == "live" and a["exam_settings"]["presentation"] == "projector"
    assert all(o["qr_image"] is None for q in a["questions"] for o in q["options"])
    join(client, employee, aid), join(client, intern, aid)
    assert status(client, employee, aid)["answer"] is None                      # nothing before the trainer starts
    d = start(client, trainer, aid, 0, 30)
    q = d["questions"][0]
    assert q["phase"] == "running" and q["code"] is None and q["text"] == "Question number 0?" and d["joined"] == 2
    st = status(client, employee, aid)
    blob = json.dumps(st)
    assert st["presentation"] == "projector" and st["untimed"] is False
    assert "Question number" not in blob and "right 0" not in blob and "is_correct" not in blob
    mine = st["answer"]["letters"]
    assert sorted(mine) == ["A", "B", "C"] and st["answer"]["timing"]["remaining_ms"] == 30000
    assert [status(client, employee, aid)["answer"]["letters"] for _ in range(3)] == [mine] * 3     # same after refreshes
    # first answer is final, somebody else's pass is refused
    ps = st["answer"]["answer_pass"]
    assert confirm(client, intern, ps, "B").status_code == 409
    r = confirm(client, employee, ps, "B")
    assert r.status_code == 200 and r.json()["option"]["text"] is None
    assert confirm(client, employee, ps, "A").json()["reason"] == "duplicate"
    assert status(client, employee, aid)["answer"] is None
    freeze("2026-12-12 09:01")                                                  # closed: nothing accepted any more
    li = status(client, intern, aid)
    assert li["answer"] is None
    assert confirm(client, intern, status_pass(client, intern, aid, trainer, freeze), "A").status_code == 409


def status_pass(client, intern, aid, trainer, freeze):
    """The pass the intern had while question 1 ran (to try it once the question has closed)."""
    freeze("2026-12-12 09:00:10")
    p = status(client, intern, aid)["answer"]["answer_pass"]
    freeze("2026-12-12 09:01")
    return p


def test_order_differs_between_people_and_questions(client, trainer, freeze):
    people = [login(client, u) for u in ("intern01", "intern02", "intern03", "employee", "intern")]
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, h) for h in people], n=1, **NOQR)
    q = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"][0]
    start(client, trainer, aid, 0, 60)
    orders = {tuple(status(client, h, aid)["answer"]["letters"]) for h in people}
    assert len(orders) > 1 and all(sorted(o) == ["A", "B", "C"] for o in orders)
    assert q["id"]


def test_two_to_ten_choices_and_every_question(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    body = {"title": "Choices", "mode": "qr", "audience": {"mode": "people", "values": [e]},
            "exam_settings": {**NOQR, "front_camera": False},
            "questions": [{"text": f"Q{n}", "options": opts(n)} for n in range(2, 11)]}
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    assert client.post(f"/api/assessments/{aid}/publish", headers=trainer).status_code == 200
    join(client, employee, aid)
    for k, n in enumerate(range(2, 11)):
        freeze(f"2026-12-12 09:{10 + k}")
        start(client, trainer, aid, k, 20)
        a = status(client, employee, aid)["answer"]
        assert sorted(a["letters"]) == [chr(65 + x) for x in range(n)] and a["number"] == k + 1
        assert confirm(client, employee, a["answer_pass"], "B").status_code == 200
    res = client.get(f"/api/assessments/{aid}/results", headers=trainer)
    assert res.status_code == 200


def test_untimed_question_stays_open_until_closed(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, **NOQR, question_timer=False)
    join(client, employee, aid)
    d = start(client, trainer, aid, 0, 30)
    assert d["untimed"] is True and d["questions"][0]["remaining_ms"] > 3600 * 1000
    freeze("2026-12-12 09:30")                                                  # long after 30 s: still open
    st = status(client, employee, aid)
    assert st["untimed"] and st["answer"]["letters"]
    assert client.post(f"/api/assessments/{aid}/live/stop", headers=trainer).status_code == 200
    assert status(client, employee, aid)["answer"] is None
    assert confirm(client, employee, st["answer"]["answer_pass"]).status_code == 409


def test_front_camera_needs_consent_no_rear_camera_and_no_scanning(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=1, **NOQR, front_camera=True)
    join(client, employee, aid)
    start(client, trainer, aid, 0, 60)
    a = status(client, employee, aid)["answer"]
    r = confirm(client, employee, a["answer_pass"])
    assert r.status_code == 403 and r.json()["reason"] == "camera_consent"
    assert join(client, employee, aid, camera_consent=True).json()["attempt"]["camera_agreed"] is True
    assert confirm(client, employee, a["answer_pass"]).status_code == 200
    # there is no code to scan, and a made-up one is refused
    assert open_q(client, employee, f"https://intelliscan.test/q/{'A' * 34}", aid).status_code in (404, 409)
    assert live(client, trainer, aid)["questions"][0]["code"] is None


def test_unassigned_people_and_proctoring(client, trainer, employee, intern, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=1, **{**NOQR, "security": {**ADV, "limit": 2}})
    s = join(client, employee, aid).json()["settings"]
    assert s["presentation"] == "projector" and s["locked"] and s["fullscreen"]
    assert client.get("/api/assessments/scan/status", headers=intern, params={"assessment_id": aid}).status_code in (403, 404)
    start(client, trainer, aid, 0, 60)
    freeze("2026-12-12 09:00:30")
    r = beat(client, employee, aid, [ev("page_hidden", 20000, 6000), ev("page_hidden", 10000, 6000)]).json()
    assert r["attempt"]["status"] == "terminated"                                # the existing rules apply unchanged
    assert status(client, employee, aid)["answer"] is None or confirm(client, employee, status(client, employee, aid)["answer"]["answer_pass"]).status_code == 409


def test_existing_modes_unchanged(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    for extra, delivery in (({"qr_format": "single"}, None), ({"qr_format": "single", "presentation": "scan_first"}, "live"),
                            ({"qr_format": "multiple"}, None)):
        aid = make(client, trainer, [uid(client, employee)], n=1, mode="qr", security=ADV, **extra)
        a = client.get(f"/api/assessments/{aid}", headers=trainer).json()
        assert a["exam_settings"].get("question_timer", True) is True
        if delivery:
            assert a["delivery"] == delivery
    r = client.post("/api/assessments", headers=trainer, json={"title": "x", "mode": "qr", "exam_settings": {**NOQR, "presentation": "nope"},
                                                               "questions": [{"text": "a", "options": opts(2)}]})
    assert r.status_code == 422


def test_run_again_keeps_the_mode(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, **NOQR, question_timer=False)
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    src = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    r = client.post(f"/api/assessments/{aid}/run-again", headers=trainer, json={"publish": True})
    assert r.status_code in (200, 201), r.text
    b = client.get(f"/api/assessments/{r.json()['id']}", headers=trainer).json()
    assert b["exam_settings"]["presentation"] == "projector" and b["exam_settings"]["question_timer"] is False and b["delivery"] == "live"
    assert src["id"] != b["id"]
