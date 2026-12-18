"""Release 2.6.0: the two further assessments without a QR code.

Board Question - Mobile Shuffled Answers (board_question): the big screen shows the question, the phones the answer texts
in every person's own order, lettered A, B, C... in that order. Scored by the answer itself, never by its letter.
Board Question and Answers - Mobile Option Letters (board_letters): "scan first, reveal later" without a code. People
wait, the trainer reveals; question and answers on the big screen, only letters (in places of their own) on the phones.
"""
import json

from .conftest import login
from .test_exam import join, make, uid
from .test_projector_noqr_250 import opts
from .test_security_240 import ADV, _close_assessments  # noqa: F401
from .test_single_qr import confirm, live, start, status

BQ = {"mode": "qr", "security": ADV, "qr_format": "single", "presentation": "board_question"}
BL = {"mode": "qr", "security": ADV, "qr_format": "single", "presentation": "board_letters"}


def reveal(client, trainer, aid, n):
    return client.post(f"/api/assessments/{aid}/live/reveal", headers=trainer,
                       json={"question_id": live(client, trainer, aid)["questions"][n]["id"]})


def ready(client, h, aid, qid):
    return client.post("/api/assessments/scan/ready", headers=h, json={"assessment_id": aid, "question_id": qid})


def projector(client, trainer, aid):
    r = client.get(f"/api/assessments/{aid}/projector", headers=trainer)
    assert r.status_code == 200, r.text
    return r.json()


def letter_of(answer, text):
    return next(c["letter"] for c in answer["choices"] if c["text"] == text)


# --------------------------------------------------------------------------- Board Question - Mobile Shuffled Answers
def test_board_question_sends_shuffled_answer_texts_and_scores_by_answer(client, trainer, employee, intern, freeze):
    e, i = uid(client, employee), uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e, i], n=2, **BQ)
    a = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    assert a["delivery"] == "live" and a["exam_settings"]["presentation"] == "board_question"
    join(client, employee, aid), join(client, intern, aid)
    assert status(client, employee, aid)["answer"] is None                     # nothing before the trainer starts
    d = start(client, trainer, aid, 0, 30)
    assert d["questions"][0]["phase"] == "running" and d["questions"][0]["code"] is None
    st = status(client, employee, aid)
    blob = json.dumps(st)
    assert st["presentation"] == "board_question"
    assert "Question number" not in blob and "is_correct" not in blob and "because" not in blob
    ans = st["answer"]
    # 2.6.2: the labels are shuffled too, never the plain A, B, C from top to bottom
    assert sorted(ans["letters"]) == ["A", "B", "C"] and [c["letter"] for c in ans["choices"]] == ans["letters"]
    assert ans["letters"] != ["A", "B", "C"]
    assert sorted(c["text"] for c in ans["choices"]) == ["other 0", "right 0", "wrong 0"]
    assert ans["timing"]["remaining_ms"] == 30000
    assert [status(client, employee, aid)["answer"]["choices"] for _ in range(3)] == [ans["choices"]] * 3
    # the employee chooses the right answer by its text, the intern a wrong one: scored by the answer, not the letter
    right = letter_of(ans, "right 0")
    r = confirm(client, employee, ans["answer_pass"], right)
    assert r.status_code == 200 and r.json()["option"]["letter"] == right and r.json()["option"]["text"] is None
    dup = confirm(client, employee, ans["answer_pass"], "A")
    assert dup.status_code == 409 and dup.json()["reason"] == "duplicate" and f"option {right}." in dup.json()["message"]
    ia = status(client, intern, aid)["answer"]
    assert confirm(client, intern, ia["answer_pass"], letter_of(ia, "wrong 0")).status_code == 200
    me = status(client, employee, aid)
    assert me["answer"] is None and me["last_answer"]["letter"] == right
    # 'D' does not exist for three answers
    freeze("2026-12-12 09:01")
    start(client, trainer, aid, 1, 30)
    a2 = status(client, employee, aid)["answer"]
    assert confirm(client, employee, a2["answer_pass"], "D").status_code == 422
    freeze("2026-12-12 09:02")
    assert client.post(f"/api/assessments/{aid}/release", headers=trainer, params={"released": True}).status_code == 200
    res = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    q1 = res["questions"][0]
    assert q1["is_correct"] is True and q1["your_answer"]["letter"] == right and q1["correct_answer"]["letter"] == right
    assert client.get(f"/api/assessments/{aid}/me", headers=intern).json()["questions"][0]["is_correct"] is False


def test_board_question_letters_differ_between_people(client, trainer, freeze):
    people = [login(client, u) for u in ("intern01", "intern02", "intern03", "employee", "intern")]
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, h) for h in people], n=3, **BQ)
    seen = set()
    for n in range(3):
        freeze(f"2026-12-12 09:0{n}")
        start(client, trainer, aid, n, 30)
        for h in people:
            ans = status(client, h, aid)["answer"]
            seen.add(letter_of(ans, f"right {n}"))
            orders = tuple(c["text"] for c in ans["choices"])
            assert len(set(orders)) == 3
    assert len(seen) > 1                       # the correct answer has a different letter on different phones


def test_board_question_projector_shows_no_answers_and_released_answer_without_letter(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, **BQ)
    start(client, trainer, aid, 0, 30)
    p = projector(client, trainer, aid)["question"]
    assert p["text"] == "Question number 0?" and p["options"] == [] and p["code"] is None and p["phase"] == "running"
    assert len(live(client, trainer, aid)["questions"][0]["options"]) == 3          # the trainer still sees them
    freeze("2026-12-12 09:01")
    qid = live(client, trainer, aid)["questions"][0]["id"]
    r = client.post(f"/api/assessments/{aid}/projector/show", headers=trainer,
                    json={"question_id": qid, "show": True, "answer": True})
    assert r.status_code == 200, r.text
    p = projector(client, trainer, aid)["question"]
    assert p["answer_shown"] and p["options"] == [{"letter": None, "text": "right 0", "image": None, "is_correct": True}]


def test_board_question_two_to_ten_answers(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    body = {"title": "Choices", "mode": "qr", "audience": {"mode": "people", "values": [e]},
            "exam_settings": {**BQ, "front_camera": False},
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
        assert sorted(a["letters"]) == [chr(65 + x) for x in range(n)] and a["letters"] != sorted(a["letters"])
        assert [c["letter"] for c in a["choices"]] == a["letters"] and len({c["text"] for c in a["choices"]}) == n
        assert confirm(client, employee, a["answer_pass"], letter_of(a, "answer 1")).status_code == 200
    assert client.post(f"/api/assessments/{aid}/release", headers=trainer, params={"released": True}).status_code == 200
    me = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    assert all(q["is_correct"] for q in me["questions"])


# --------------------------------------------------------------------------- Board Question and Answers - Mobile Option Letters
def test_board_letters_wait_ready_reveal_answer(client, trainer, employee, intern, freeze):
    e, i = uid(client, employee), uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e, i], n=2, **BL)
    assert client.get(f"/api/assessments/{aid}", headers=trainer).json()["delivery"] == "live"
    join(client, employee, aid), join(client, intern, aid)
    d = start(client, trainer, aid, 0, 30)
    q = d["questions"][0]
    assert q["phase"] == "scanning" and q["hidden"] and q["text"] is None and q["code"] is None and q["ready"] == 0
    p = projector(client, trainer, aid)["question"]
    assert p["phase"] == "scanning" and p["text"] is None and p["options"] == [] and p["code"] is None
    st = status(client, employee, aid)
    assert st["current"]["phase"] == "scanning" and st["current"]["ready"] is False and st["answer"] is None
    r = ready(client, employee, aid, q["id"])
    assert r.status_code == 200 and r.json()["ready"] is True and "letters" not in json.dumps(r.json())
    assert ready(client, employee, aid, q["id"]).status_code == 200                # twice changes nothing
    assert status(client, employee, aid)["current"]["ready"] is True
    assert live(client, trainer, aid)["questions"][0]["ready"] == 1
    # the time starts only with the reveal
    freeze("2026-12-12 09:02")
    rv = reveal(client, trainer, aid, 0)
    assert rv.status_code == 200 and rv.json()["questions"][0]["remaining_ms"] == 30000
    assert reveal(client, trainer, aid, 0).json()["questions"][0]["remaining_ms"] == 30000   # again: unchanged
    p = projector(client, trainer, aid)["question"]
    assert p["text"] == "Question number 0?" and [o["letter"] for o in p["options"]] == ["A", "B", "C"]
    st = status(client, employee, aid)
    blob = json.dumps(st)
    assert "Question number" not in blob and "right 0" not in blob and "is_correct" not in blob
    ans = st["answer"]
    assert sorted(ans["letters"]) == ["A", "B", "C"] and ans["choices"] is None and ans["timing"]["remaining_ms"] == 30000
    assert ready(client, employee, aid, q["id"]).status_code == 409               # nothing to wait for any more
    # the letter keeps its meaning on every phone: A is the projector's A (the right answer)
    assert confirm(client, employee, ans["answer_pass"], "A").json()["option"]["letter"] == "A"
    # somebody who was not on the waiting screen may still answer once it is revealed
    ia = status(client, intern, aid)["answer"]
    assert ia is not None and confirm(client, intern, ia["answer_pass"], "B").status_code == 200
    freeze("2026-12-12 09:03")
    client.post(f"/api/assessments/{aid}/release", headers=trainer, params={"released": True})
    assert client.get(f"/api/assessments/{aid}/me", headers=employee).json()["questions"][0]["is_correct"] is True
    assert client.get(f"/api/assessments/{aid}/me", headers=intern).json()["questions"][0]["is_correct"] is False


def test_board_letters_order_differs_and_stays(client, trainer, freeze):
    people = [login(client, u) for u in ("intern01", "intern02", "intern03", "employee", "intern")]
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, h) for h in people], n=1, **BL)
    start(client, trainer, aid, 0, 60)
    assert reveal(client, trainer, aid, 0).status_code == 200
    orders = [tuple(status(client, h, aid)["answer"]["letters"]) for h in people]
    assert len(set(orders)) > 1
    assert [tuple(status(client, h, aid)["answer"]["letters"]) for h in people] == orders


def test_board_letters_ready_is_refused_where_it_does_not_belong(client, trainer, employee, intern, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, **BL, front_camera=True)
    join(client, employee, aid)
    qid = live(client, trainer, aid)["questions"][0]["id"]
    assert ready(client, employee, aid, qid).json()["reason"] == "not_waiting"     # not started yet
    start(client, trainer, aid, 0, 60)
    assert ready(client, intern, aid, qid).status_code in (403, 404)               # not assigned
    r = ready(client, employee, aid, qid)
    assert r.status_code == 403 and r.json()["reason"] == "camera_consent"         # the camera notice comes first
    join(client, employee, aid, camera_consent=True)
    assert ready(client, employee, aid, qid).status_code == 200
    other = make(client, trainer, [uid(client, employee)], n=1, mode="qr", security=ADV, qr_format="single",
                 presentation="scan_first")
    oq = live(client, trainer, other)["questions"][0]["id"]
    assert ready(client, employee, other, oq).json()["reason"] == "not_waiting"    # scan first still needs the code


def test_board_letters_untimed(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=1, **BL, question_timer=False)
    join(client, employee, aid)
    start(client, trainer, aid, 0, 30)
    rv = reveal(client, trainer, aid, 0).json()
    assert rv["untimed"] is True and rv["questions"][0]["remaining_ms"] > 3600 * 1000
    freeze("2026-12-12 09:30")
    a = status(client, employee, aid)["answer"]
    assert a is not None
    assert client.post(f"/api/assessments/{aid}/live/stop", headers=trainer).status_code == 200
    assert confirm(client, employee, a["answer_pass"], "A").status_code == 409


# --------------------------------------------------------------------------- both
def test_run_again_and_edit_keep_both_modes(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    for mode in (BQ, BL):
        aid = make(client, trainer, [uid(client, employee)], n=2, **mode, question_timer=False, front_camera=True)
        client.post(f"/api/assessments/{aid}/close", headers=trainer)
        r = client.post(f"/api/assessments/{aid}/run-again", headers=trainer, json={"publish": True})
        assert r.status_code in (200, 201), r.text
        b = client.get(f"/api/assessments/{r.json()['id']}", headers=trainer).json()
        s = b["exam_settings"]
        assert (s["presentation"], s["question_timer"], s["front_camera"], b["delivery"]) == \
            (mode["presentation"], False, True, "live")
    # an edited draft keeps it too
    draft = make(client, trainer, [uid(client, employee)], n=1, publish=False, **BQ)
    body = client.get(f"/api/assessments/{draft}", headers=trainer).json()
    upd = {"title": "Edited", "mode": "qr", "exam_settings": {**body["exam_settings"], "presentation": "board_letters"},
           "questions": [{"text": "New?", "options": opts(4)}]}
    r = client.put(f"/api/assessments/{draft}", headers=trainer, json=upd)
    assert r.status_code == 200, r.text
    e = client.get(f"/api/assessments/{draft}", headers=trainer).json()
    assert e["exam_settings"]["presentation"] == "board_letters" and e["delivery"] == "live"


def test_board_modes_refuse_other_deliveries_and_keep_others_unchanged(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    for mode in (BQ, BL):
        aid = make(client, trainer, [uid(client, employee)], n=1, **mode)
        assert client.patch(f"/api/assessments/{aid}/delivery", headers=trainer, json={"delivery": "timed"}).status_code == 409
    # the countdown switch only exists without a code: other assessments keep their timers
    aid = make(client, trainer, [uid(client, employee)], n=1, mode="qr", security=ADV, qr_format="single",
               presentation="scan_first", question_timer=False)
    s = client.get(f"/api/assessments/{aid}", headers=trainer).json()["exam_settings"]
    assert s["question_timer"] is True and s["presentation"] == "scan_first"
    aid = make(client, trainer, [uid(client, employee)], n=1, mode="qr", security=ADV, qr_format="multiple",
               presentation="board_question")
    s = client.get(f"/api/assessments/{aid}", headers=trainer).json()["exam_settings"]
    assert s["presentation"] == "standard" and s["front_camera"] is False        # only with one code per question


def test_heartbeat_while_the_assessment_is_deleted_is_not_a_server_error(client, trainer, employee, monkeypatch):
    """Found in the 2.6.0 dry run: the attempt disappears between finding and locking it (the trainer deleted the
    assessment while a phone was sending its heartbeat). The phone now gets 404 instead of a 500."""
    from app.routers import exam
    aid = make(client, trainer, [uid(client, employee)], n=1, **BQ)
    assert join(client, employee, aid).status_code == 200
    monkeypatch.setattr(exam.svc, "lock", lambda db, att_id: None)
    r = client.post(f"/api/exam/{aid}/heartbeat", headers=employee, json={"tab": "tab-one-1", "events": []})
    assert r.status_code == 404 and r.json()["reason"] == "gone"


def test_board_question_labels_shuffled_stable_and_scored_by_answer():
    """2.6.2: Board Question phones show shuffled labels as well as shuffled answers. Every label maps back to exactly
    one answer, the mapping is the same on every call, and the label never reads A, B, C, D in order."""
    from types import SimpleNamespace as NS
    from app.routers import assessments as ar
    a = NS(exam_settings={"qr_format": "single", "presentation": "board_question"}, mode="qr")
    assert ar.xs.board_question(a)
    for qid in range(1, 40):
        for n in (2, 3, 4, 5):
            q = NS(id=qid, options=[])
            q.options = [NS(letter=chr(65 + k), question=q, text=f"t{k}") for k in range(n)]
            for user in (1, 2, 3, 17):
                labels, order = ar.label_order(user, q), ar.letter_order(user, q)
                assert sorted(labels) == [chr(65 + k) for k in range(n)] and labels != sorted(labels)
                assert ar.label_order(user, q) == labels                          # stable after a refresh
                ch = ar.choices_for(user, q)
                assert [c["letter"] for c in ch] == labels
                for c in ch:                                                       # pressing a label finds its answer
                    o = ar.option_shown_as(a, user, q, c["letter"])
                    assert o.text == c["text"] and ar.shown_letter(a, user, o) == c["letter"]
                assert ar.option_shown_as(a, user, q, chr(65 + n)) is None
