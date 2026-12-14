"""One QR code per question: the code on the big screen, the pass on the phone, and what each of them may do."""
import json

import pytest

from .conftest import login
from .test_exam import join, make, uid
from .test_security_240 import ADV, _close_assessments  # noqa: F401  (autouse: ends what a test left open)

SINGLE = {"mode": "qr", "security": ADV, "qr_format": "single"}


def single(client, trainer, people, n=3, **kw):
    return make(client, trainer, people, n=n, **{**SINGLE, **kw})


def live(client, trainer, aid):
    r = client.get(f"/api/assessments/{aid}/live", headers=trainer)
    assert r.status_code == 200, r.text
    return r.json()


def code(client, trainer, aid, n=0):
    c = live(client, trainer, aid)["questions"][n]["code"]
    return c and c["url"]


def open_q(client, h, payload, aid=None):
    return client.post("/api/assessments/scan/question", headers=h, json={"payload": payload, "assessment_id": aid})


def confirm(client, h, answer_pass, letter="A"):
    return client.post("/api/assessments/scan/answer", headers=h, json={"answer_pass": answer_pass, "letter": letter})


def ident(client, h, payload, aid=None):
    return client.post("/api/assessments/scan/identify", headers=h, json={"payload": payload, "assessment_id": aid}).json()


def status(client, h, aid):
    r = client.get("/api/assessments/scan/status", headers=h, params={"assessment_id": aid})
    assert r.status_code == 200, r.text
    return r.json()


def start(client, trainer, aid, n, seconds=60):
    q = live(client, trainer, aid)["questions"][n]
    r = client.post(f"/api/assessments/{aid}/live/start", headers=trainer, json={"question_id": q["id"], "seconds": seconds})
    assert r.status_code == 200, r.text
    return r.json()


def delivery(client, trainer, aid, kind="live"):
    assert client.patch(f"/api/assessments/{aid}/delivery", headers=trainer, json={"delivery": kind}).status_code == 200


# --------------------------------------------------------------------------- the normal way
def test_scan_choose_confirm_and_no_text_anywhere(client, trainer, employee):
    e = uid(client, employee)
    aid = single(client, trainer, [e])
    s = join(client, employee, aid).json()["settings"]
    assert s["qr_format"] == "single" and s["scanner"] == "privacy" and s["fullscreen"] and s["locked"] and s["blackout"] is False
    assert next(a for a in client.get("/api/exam/active", headers=employee).json()["items"] if a["id"] == aid)["qr_format"] == "single"
    url = code(client, trainer, aid)
    seen = client.post("/api/assessments/scan/identify", headers=employee, json={"payload": url, "assessment_id": aid})
    assert seen.json() == {"type": "question", "valid": True, "question": 1, "assessment_id": aid}
    opened = open_q(client, employee, url, aid)
    assert opened.status_code == 200 and opened.json()["letters"] == ["A", "B", "C"] and opened.json()["already_answered"] is None
    assert status(client, employee, aid)["answered"] == 0                                  # scanning answers nothing
    done = confirm(client, employee, opened.json()["answer_pass"], "B")
    assert done.status_code == 200 and done.json()["option"] == {"letter": "B", "text": None}
    second = confirm(client, employee, opened.json()["answer_pass"], "A")
    assert second.status_code == 409 and second.json()["reason"] == "duplicate"
    assert "already answered" in ident(client, employee, url, aid)["message"]
    again = open_q(client, employee, url, aid).json()
    assert again["answer_pass"] is None and again["already_answered"]["letter"] == "B"
    st = client.get("/api/assessments/scan/status", headers=employee, params={"assessment_id": aid})
    me = client.get(f"/api/assessments/{aid}/me", headers=employee)
    for r in (seen, opened, done, second, st, me):
        for leak in ("Question number", "right", "wrong 0", "other 0", "is_correct", "because-"):
            assert leak not in r.text, (leak, r.text)
    q = live(client, trainer, aid)["questions"][0]                                        # response counts as before
    assert q["responses"] == 1 and [o["count"] for o in q["options"]] == [0, 1, 0]
    assert all(o["qr_url"] is None and o["qr_image"] is None for o in q["options"])


@pytest.mark.parametrize("n", [2, 10])
def test_two_to_ten_options(client, trainer, employee, n):
    body = {"title": "Options", "mode": "qr", "audience": {"mode": "people", "values": [uid(client, employee)]},
            "exam_settings": {"qr_format": "single"},
            "questions": [{"text": "Many?", "options": [{"text": f"o{i}", "is_correct": i == 0} for i in range(n)]}]}
    aid = client.post("/api/assessments", headers=trainer, json=body).json()["id"]
    client.post(f"/api/assessments/{aid}/publish", headers=trainer)
    r = open_q(client, employee, code(client, trainer, aid)).json()
    assert r["letters"] == list("ABCDEFGHIJ")[:n]
    assert confirm(client, employee, r["answer_pass"], "K").status_code == 422
    assert confirm(client, employee, r["answer_pass"], r["letters"][-1].lower()).status_code == 200


# --------------------------------------------------------------------------- what is refused
@pytest.mark.parametrize("seconds", [30, 900, 3600])
def test_one_fixed_code_until_the_question_ends(client, trainer, employee, intern, freeze, seconds):
    from datetime import datetime, timedelta
    t0 = datetime(2026, 12, 14, 9, 0, 0, 123456)
    at = lambda s: freeze((t0 + timedelta(seconds=s)).isoformat(sep=" "))      # noqa: E731
    at(0)
    aid = single(client, trainer, [uid(client, employee), uid(client, intern)])
    delivery(client, trainer, aid)
    assert code(client, trainer, aid, 0) is None                                          # nothing before the start
    start(client, trainer, aid, 0, seconds)
    first = code(client, trainer, aid, 0)
    assert first and code(client, trainer, aid, 1) is None
    for s in {1, 29, seconds // 2, seconds - 1}:                                          # polling, refreshing
        at(s)
        assert code(client, trainer, aid, 0) == first
        p = open_q(client, employee, first, aid)
        assert p.status_code == 200, (s, p.text)
    assert confirm(client, employee, p.json()["answer_pass"], "A").status_code == 200
    assert code(client, trainer, aid, 0) == first and open_q(client, intern, first).status_code == 200    # an answer arrived
    at(seconds)
    late = open_q(client, intern, first)
    assert late.status_code == 409 and late.json()["reason"] == "time_up"                   # dead in the same second
    assert "Time is up for question 1" in ident(client, intern, first, aid)["message"]
    start(client, trainer, aid, 1, seconds)
    second = code(client, trainer, aid, 1)
    assert second not in (None, first) and open_q(client, intern, first).json()["reason"] == "time_up"
    assert open_q(client, intern, second).json()["question"]["number"] == 2


def test_timer_changes_keep_the_code(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00:00")
    aid = single(client, trainer, [uid(client, employee)])
    delivery(client, trainer, aid)
    start(client, trainer, aid, 0, 30)
    first = code(client, trainer, aid)
    adjust = lambda **b: client.post(f"/api/assessments/{aid}/live/adjust", headers=trainer, json=b)      # noqa: E731
    for body in ({"add_seconds": 600}, {"add_seconds": -60}, {"remaining_s": 300}):
        r = adjust(**body)
        assert r.status_code == 200 and r.json()["questions"][0]["code"]["url"] == first, body
    freeze("2026-12-14 09:04:59")                                                         # far beyond the first 30 s
    assert code(client, trainer, aid) == first
    p = open_q(client, employee, first).json()["answer_pass"]
    assert adjust(remaining_s=1).status_code == 200                                       # shortened: the deadline counts
    freeze("2026-12-14 09:05:00")
    assert open_q(client, employee, first).json()["reason"] == "time_up"
    assert confirm(client, employee, p).json()["reason"] == "time_up"
    assert adjust(add_seconds=60).status_code == 409                                      # an ended question stays ended


def test_stopping_kills_the_code_at_once_and_a_restart_makes_another(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00:00.000100")
    aid = single(client, trainer, [uid(client, employee)])
    delivery(client, trainer, aid)
    q = start(client, trainer, aid, 0, 3600)["questions"][0]
    first = code(client, trainer, aid)
    p = open_q(client, employee, first).json()["answer_pass"]
    assert client.post(f"/api/assessments/{aid}/live/stop", headers=trainer).status_code == 200
    assert open_q(client, employee, first).json()["reason"] == "time_up"
    sheet = code(client, trainer, aid)                                                    # only for approved rescans
    assert sheet != first and open_q(client, employee, sheet).json()["reason"] == "time_up"
    assert client.post(f"/api/assessments/{aid}/live/reset", headers=trainer, json={"question_id": q["id"]}).status_code == 200
    assert code(client, trainer, aid) is None and open_q(client, employee, first).json()["reason"] == "not_started"
    freeze("2026-12-14 09:00:00.000900")                                                  # again within the same second
    start(client, trainer, aid, 0, 3600)
    new = code(client, trainer, aid)
    assert new not in (first, sheet)
    for old in (first, sheet):
        r = open_q(client, employee, old)
        assert r.status_code == 409 and r.json()["reason"] == "code_expired"
        assert ident(client, employee, old, aid)["message"] == "This code has expired. Scan the code that is on the big screen now."
    assert confirm(client, employee, p).json()["reason"] == "scan_again"                  # the old pass is dead too
    assert confirm(client, employee, open_q(client, employee, new).json()["answer_pass"], "B").status_code == 200


def test_rescan_after_the_end_needs_the_sheets_code(client, trainer, employee, intern, freeze):
    freeze("2026-12-14 09:00:00")
    aid = single(client, trainer, [uid(client, employee), uid(client, intern)])
    delivery(client, trainer, aid)
    q = start(client, trainer, aid, 0, 60)["questions"][0]
    first = code(client, trainer, aid)
    confirm(client, employee, open_q(client, employee, first).json()["answer_pass"], "A")
    client.post(f"/api/assessments/{aid}/live/stop", headers=trainer)
    rid = client.post("/api/rescans", headers=employee, json={"question_id": q["id"], "reason": "Tapped the wrong letter"}).json()["id"]
    assert client.post(f"/api/rescans/{rid}/decide", headers=trainer, json={"approve": True}).status_code == 200
    assert open_q(client, employee, first).json()["reason"] == "code_expired"             # dead for everybody
    sheet = code(client, trainer, aid)
    assert open_q(client, intern, sheet).json()["reason"] == "time_up"                    # no permission
    assert confirm(client, employee, open_q(client, employee, sheet).json()["answer_pass"], "C").json()["replaced"] is True


def test_self_paced_code_is_fixed_and_dies_with_the_assessment(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00:00")
    aid = single(client, trainer, [uid(client, employee)])
    codes = [code(client, trainer, aid, n) for n in range(3)]
    assert len(set(codes)) == 3
    freeze("2026-12-14 11:00:00")
    assert [code(client, trainer, aid, n) for n in range(3)] == codes and open_q(client, employee, codes[2]).status_code == 200
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert open_q(client, employee, codes[2]).status_code == 409
    assert code(client, trainer, aid, 2) != codes[2]


def test_forged_and_foreign_codes(client, trainer, employee, intern):
    e = uid(client, employee)
    aid, other = single(client, trainer, [e]), single(client, trainer, [uid(client, intern)], security=None)
    good = code(client, trainer, aid)
    token = good.rsplit("/", 1)[1]
    flipped = token[:-1] + ("A" if token[-1] != "A" else "Q")
    for bad in (token[:-3] + "AAA", "A" * len(token), "x", "äöü", flipped[1:], good + "zzzz"):
        assert open_q(client, employee, f"https://x.example/q/{bad}").status_code == 404, bad
    assert client.get(f"/api/public/qr/q/{'A' * len(token)}.png").status_code == 404
    assert client.get(f"/api/public/qr/q/{token}.png").headers["content-type"] == "image/png"
    theirs = code(client, trainer, other)
    assert open_q(client, employee, theirs).status_code == 403
    assert ident(client, employee, theirs) == {"type": "question", "valid": False,
                                               "message": "This code is not part of your assessment."}
    assert open_q(client, employee, good, other).status_code == 409                      # the scanner of another one
    assert open_q(client, trainer, good).status_code == 403
    # A pass belongs to one person.
    p = open_q(client, employee, good).json()["answer_pass"]
    with_other = single(client, trainer, [e, uid(client, intern)], security=None)
    assert confirm(client, intern, p).status_code == 409
    assert confirm(client, employee, p[:-4] + "AAAA").json()["reason"] == "scan_again"
    assert with_other and confirm(client, employee, token).json()["reason"] == "scan_again"    # a code is not a pass


def test_only_the_running_question(client, trainer, employee, freeze):
    freeze("2026-12-14 10:00:00")
    e = uid(client, employee)
    aid = single(client, trainer, [e])
    delivery(client, trainer, aid)
    assert code(client, trainer, aid, 0) is None
    start(client, trainer, aid, 0, 20)
    first = code(client, trainer, aid, 0)
    p = open_q(client, employee, first).json()
    assert p["timing"]["phase"] == "running" and status(client, employee, aid)["current"]["number"] == 1
    assert code(client, trainer, aid, 1) is None
    freeze("2026-12-14 10:00:25")                                                         # time is over
    assert confirm(client, employee, p["answer_pass"]).json()["reason"] == "time_up"
    assert open_q(client, employee, first).json()["reason"] == "time_up"                   # genuine, but over
    start(client, trainer, aid, 1, 60)
    assert confirm(client, employee, p["answer_pass"]).json()["reason"] == "time_up"       # previous pass
    p2 = open_q(client, employee, code(client, trainer, aid, 1)).json()
    freeze("2026-12-14 10:01:20")                                                         # still the same question
    assert confirm(client, employee, p2["answer_pass"], "C").status_code == 200
    s = status(client, employee, aid)
    assert s["current"]["answered"] and s["last_answer"]["letter"] == "C" and s["last_answer"]["number"] == 2
    freeze("2026-12-14 10:02:00")
    assert status(client, employee, aid)["current"] is None and status(client, employee, aid)["next"]["number"] == 3


def test_restarted_question_needs_a_new_scan(client, trainer, employee, freeze):
    freeze("2026-12-14 11:00:00")
    aid = single(client, trainer, [uid(client, employee)])
    q = start(client, trainer, aid, 0)["questions"][0]
    p = open_q(client, employee, code(client, trainer, aid)).json()["answer_pass"]
    freeze("2026-12-14 11:00:10")
    assert client.post(f"/api/assessments/{aid}/live/reset", headers=trainer, json={"question_id": q["id"]}).status_code == 200
    start(client, trainer, aid, 0)
    assert confirm(client, employee, p).json()["reason"] == "scan_again"


def test_self_paced_pass_lasts_half_an_hour(client, trainer, employee, freeze):
    freeze("2026-12-14 12:00:00")
    aid = single(client, trainer, [uid(client, employee)])
    p = open_q(client, employee, code(client, trainer, aid)).json()["answer_pass"]
    p2 = open_q(client, employee, code(client, trainer, aid, 1)).json()["answer_pass"]
    freeze("2026-12-14 12:30:00")
    assert confirm(client, employee, p).status_code == 200
    freeze("2026-12-14 12:30:01")
    assert confirm(client, employee, p2).json()["reason"] == "scan_again"


def test_automatic_progression_moves_the_phone(client, trainer, employee, freeze):
    freeze("2026-12-14 13:00:00")
    aid = single(client, trainer, [uid(client, employee)], publish=False)
    body = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    assert live(client, trainer, aid)["questions"][0]["code"] is None                      # a draft has no codes
    client.post(f"/api/assessments/{aid}/durations", headers=trainer, json={"seconds": 30})
    delivery(client, trainer, aid, "timed")
    assert client.post(f"/api/assessments/{aid}/publish", headers=trainer).status_code == 200
    s = status(client, employee, aid)
    assert s["auto"] and s["current"]["number"] == 1 and s["next"] == {"number": 2, "opens_at": s["current"]["closes_at"]}
    first = code(client, trainer, aid, 0)
    assert code(client, trainer, aid, 1) is None
    freeze("2026-12-14 13:00:31")
    assert open_q(client, employee, first).json()["reason"] == "time_up" and code(client, trainer, aid, 1) != first
    s = status(client, employee, aid)
    assert s["current"]["number"] == 2 and not s["current"]["answered"] and body["question_count"] == s["total"]
    freeze("2026-12-14 13:02:00")
    assert status(client, employee, aid)["state"] == "ended"
    assert open_q(client, employee, code(client, trainer, aid, 2)).status_code == 409


def test_answer_codes_and_question_codes_do_not_mix(client, trainer, employee):
    e = uid(client, employee)
    one = single(client, trainer, [e], security=None)
    many = make(client, trainer, [e], mode="qr")
    from app.database import SessionLocal
    from app.models import Assessment
    from app.services.question_codes import code_for
    with SessionLocal() as db:
        hidden = db.get(Assessment, one).questions[0].options[0].qr_token
        forged = code_for(db.get(Assessment, many).questions[0].id, db.get(Assessment, many).published_at)
    r = client.post("/api/assessments/scan", headers=employee, json={"qr_payload": hidden})
    assert r.status_code == 409 and r.json()["reason"] == "single_qr"
    assert ident(client, employee, f"http://x/a/{hidden}") == {"type": "answer", "valid": False}
    assert open_q(client, employee, f"http://x/q/{forged}").status_code == 404
    q = live(client, trainer, many)
    assert q["qr_format"] == "multiple" and q["questions"][0]["code"] is None and q["questions"][0]["options"][0]["qr_url"]


def test_stored_settings_without_a_format_stay_multiple(client, trainer, employee):
    aid = make(client, trainer, [uid(client, employee)], mode="qr", security=ADV)
    s = join(client, employee, aid).json()["settings"]
    assert s["qr_format"] == "multiple" and s["scanner"] == "normal"


# --------------------------------------------------------------------------- the rest stays as it was
def test_terminated_and_left_people_cannot_answer(client, trainer, employee):
    e = uid(client, employee)
    for how in ("end", "leave"):
        aid = single(client, trainer, [e])
        join(client, employee, aid)
        url = code(client, trainer, aid)
        p = open_q(client, employee, url).json()["answer_pass"]
        if how == "end":
            r = client.post(f"/api/assessments/{aid}/people/{e}/terminate", headers=trainer, json={"reason": "Rules broken"})
        else:
            r = client.post(f"/api/exam/{aid}/leave", headers=employee, json={"reason": "Unwell"})
        assert r.status_code == 200, r.text
        assert confirm(client, employee, p).status_code == 409 and open_q(client, employee, url).status_code == 409
        client.post(f"/api/assessments/{aid}/close", headers=trainer)


def test_all_answered_opens_the_website_again(client, trainer, employee):
    aid = single(client, trainer, [uid(client, employee)], n=2)
    join(client, employee, aid)
    assert client.get("/api/company", headers=employee).status_code == 423
    for n in (0, 1):
        assert confirm(client, employee, open_q(client, employee, code(client, trainer, aid, n)).json()["answer_pass"]).status_code == 200
    assert client.get("/api/company", headers=employee).status_code == 200


def test_authorised_rescan_replaces_once(client, trainer, employee):
    aid = single(client, trainer, [uid(client, employee)])
    url = code(client, trainer, aid)
    q = open_q(client, employee, url).json()
    confirm(client, employee, q["answer_pass"], "A")
    r = client.post("/api/rescans", headers=employee, json={"question_id": q["question"]["id"], "reason": "Tapped the wrong letter"})
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    assert client.post(f"/api/rescans/{rid}/decide", headers=trainer, json={"approve": True}).status_code == 200
    assert status(client, employee, aid)["rescan"]["question"] == 1 and ident(client, employee, url, aid)["valid"]
    again = open_q(client, employee, url).json()
    assert again["rescan"] and again["already_answered"]["letter"] == "A"
    assert confirm(client, employee, again["answer_pass"], "C").json()["replaced"] is True
    assert confirm(client, employee, again["answer_pass"], "B").status_code == 409
    assert status(client, employee, aid)["last_answer"]["letter"] == "C"


def test_phones_are_told_when_the_question_changes(client, trainer, employee):
    aid = single(client, trainer, [uid(client, employee)])
    with client.websocket_connect("/api/live/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": employee["Authorization"].split()[1]}))
        assert ws.receive_json()["type"] == "hello"
        start(client, trainer, aid, 0)
        got = [ws.receive_json() for _ in range(1)]
        while got[-1]["type"] != "question":
            got.append(ws.receive_json())
        assert got[-1] == {"type": "question", "assessment_id": aid}                    # a hint, no content


def test_login_required(client, trainer, employee):
    aid = single(client, trainer, [uid(client, employee)], security=None)
    url = code(client, trainer, aid)
    assert client.post("/api/assessments/scan/question", json={"payload": url}).status_code == 401
    assert client.post("/api/assessments/scan/answer", json={"answer_pass": "x" * 30, "letter": "A"}).status_code == 401
    assert login(client, "intern") and client.get("/api/assessments/scan/status", headers=login(client, "intern"),
                                                  params={"assessment_id": aid}).status_code == 403
