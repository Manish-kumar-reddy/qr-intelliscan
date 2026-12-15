"""Release 2.4.2: overlay limits, joining after "Not now", Run Again with other settings, the three scanners,
"scan first, reveal later", and the front camera between the scans."""
import json

import pytest

from .conftest import login
from .test_exam import answer, beat, join, make, person, uid
from .test_security_240 import ADV, _close_assessments, ev, until, ws_auth  # noqa: F401
from .test_single_qr import code, confirm, ident, live, open_q, start, status

STRICT = {**ADV, "limit": None, "overlay_mode": "automatic", "overlay_limit": 3}
FIRST = {"mode": "qr", "security": ADV, "qr_format": "single", "presentation": "scan_first", "scanner": "privacy"}


def over(ago):
    return ev("focus_lost", ago, 2000)


def overlay_people(client, trainer, aid, who):
    return person(client, trainer, aid, who)["overlay"]


# --------------------------------------------------------------------------- 1. suspected overlays
def test_strict_mode_warns_warns_finally_and_ends(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security=STRICT)
    s = join(client, employee, aid).json()["settings"]
    assert s["overlay"] == {"limit": 3, "ends": True, "grace_s": 0} and s["blackout"] is True         # always hidden when it can end
    freeze("2026-12-12 09:20")
    r = beat(client, employee, aid, [over(600000)]).json()
    assert r["attempt"]["overlays"] == 1 and "1 of 3" in r["warnings"][0]["message"]
    assert r["warnings"][0]["kind"] == "warning" and r["warnings"][0]["about"] == "overlay"
    r = beat(client, employee, aid, [over(500000)]).json()
    assert r["warnings"][-1]["kind"] == "final_warning" and "ends automatically" in r["warnings"][-1]["message"]
    # A refresh and a new login continue the same count.
    again = join(client, employee, aid, tab="tab-two-22").json()
    assert again["attempt"]["overlays"] == 2 and again["attempt"]["switches"] == 0
    r = beat(client, employee, aid, [over(400000)], tab="tab-two-22").json()
    assert r["attempt"]["status"] == "terminated" and r["attempt"]["end_reason"] == "overlay_limit"
    assert "Suspected Circle to Search / External Overlay" in r["attempt"]["end_note"]
    p = person(client, trainer, aid, e)
    assert p["status"] == "terminated_auto" and p["overlay"] == {"count": 3, "limit": 3, "limit_reached": True, "dismissed": 0,
                                                                 "mode": "automatic"}
    assert [x["number"] for x in p["events"] if x["tallied"] and x["category"] == "suspected"] == [1, 2, 3]
    assert beat(client, employee, aid, [], tab="tab-two-22").status_code == 409


def test_one_incident_with_many_signals_counts_once(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security=STRICT)
    join(client, employee, aid)
    freeze("2026-12-12 09:20")
    x = over(600000)
    r = beat(client, employee, aid, [x, x, ev("viewport_reduced", 599000, size_pct=40), over(598500)]).json()
    assert r["attempt"]["overlays"] == 1
    r = beat(client, employee, aid, [x]).json()                              # delivered again
    assert r["attempt"]["overlays"] == 1 and r["attempt"]["switches"] == 0
    # Lost focus that turns into a hidden page is one page switch and no overlay.
    r = beat(client, employee, aid, [over(300000), ev("page_hidden", 299500, 5000)]).json()
    assert r["attempt"]["overlays"] == 1 and r["attempt"]["switches"] == 1


@pytest.mark.parametrize("mode,warned,alerted", [("hybrid", True, True), ("manual", False, True), ("review", False, False)])
def test_only_strict_mode_ends(client, trainer, employee, freeze, mode, warned, alerted):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**STRICT, "overlay_mode": mode, "overlay_limit": 2})
    s = join(client, employee, aid).json()["settings"]
    assert s["overlay"] == (None if mode == "review" else {"limit": 2, "ends": False, "grace_s": 0})
    freeze("2026-12-12 09:20")
    r = beat(client, employee, aid, [over(600000), over(500000), over(400000)]).json()
    assert r["attempt"]["status"] == "in_progress" and r["attempt"]["overlays"] == 3
    assert bool(r["warnings"]) is warned
    if warned:
        assert [w["kind"] for w in r["warnings"]] == ["final_warning", "warning", "warning"]
        assert "decides" in r["warnings"][-1]["message"]
    assert overlay_people(client, trainer, aid, e)["limit_reached"] is (mode != "review")


def test_overlay_monitoring_can_be_off_and_short_interruptions_ignored(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**STRICT, "overlay_mode": "off"})
    join(client, employee, aid)
    freeze("2026-12-12 09:20")
    r = beat(client, employee, aid, [over(600000), ev("viewport_reduced", 400000, 3000, size_pct=40)]).json()
    assert r["attempt"]["overlays"] == 0 and not r["warnings"]
    assert join(client, employee, aid).json()["settings"]["overlay"] is None
    assert not [x for x in person(client, trainer, aid, e)["events"] if x["category"] == "suspected"]
    client.post(f"/api/assessments/{aid}/close", headers=trainer)

    freeze("2026-12-12 10:00")
    aid = make(client, trainer, [e], security={**STRICT, "overlay_grace_s": 3})
    join(client, employee, aid)
    freeze("2026-12-12 10:20")
    r = beat(client, employee, aid, [ev("focus_lost", 600000, 1500)]).json()      # a notification panel
    assert r["attempt"]["overlays"] == 0 and not r["warnings"]
    still = {**ev("focus_lost", 1000), "duration_ms": None}
    r = beat(client, employee, aid, [still], open_uids=[still["uid"]], visible=False).json()
    assert r["attempt"]["overlays"] == 0                                           # not long enough yet
    freeze("2026-12-12 10:20:05")
    r = beat(client, employee, aid, [], open_uids=[still["uid"]], visible=False).json()
    assert r["attempt"]["overlays"] == 1


def test_false_alarm_lowers_the_number_and_the_trainer_can_let_them_continue(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security=STRICT)
    paper = join(client, employee, aid).json()
    answer(client, employee, aid, paper, True, upto=2)
    freeze("2026-12-12 09:10")
    beat(client, employee, aid, [over(500000), over(400000)])
    first = next(x for x in person(client, trainer, aid, e)["events"] if x["tallied"] and x["category"] == "suspected")
    client.post(f"/api/assessments/{aid}/events/{first['id']}/review", headers=trainer, json={"review": "dismissed"})
    assert overlay_people(client, trainer, aid, e)["count"] == 1
    client.post(f"/api/assessments/{aid}/events/{first['id']}/review", headers=trainer, json={"review": "open"})
    assert overlay_people(client, trainer, aid, e)["count"] == 2
    r = beat(client, employee, aid, [over(300000)]).json()
    assert r["attempt"]["status"] == "terminated"
    assert person(client, trainer, aid, e)["result"]["correct"] == 2
    url = f"/api/assessments/{aid}/people/{e}/readmit"
    assert client.post(url, headers=employee).status_code in (403, 423)
    assert join(client, employee, aid).json()["attempt"]["status"] == "terminated"         # not by themselves
    assert client.post(url, headers=trainer).status_code == 200
    back = join(client, employee, aid).json()
    assert back["attempt"]["status"] == "in_progress" and back["attempt"]["deadline_at"] == paper["attempt"]["deadline_at"]
    assert back["attempt"]["overlays"] == 2 and sum(bool(q["option_id"]) for q in back["questions"]) == 2
    assert overlay_people(client, trainer, aid, e)["dismissed"] == 1
    r = beat(client, employee, aid, [over(100000)]).json()                                # the next one ends it again
    assert r["attempt"]["status"] == "terminated" and person(client, trainer, aid, e)["result"]["correct"] == 2


def test_a_disqualified_or_finished_person_cannot_come_back(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**STRICT, "overlay_limit": 1})
    join(client, employee, aid)
    freeze("2026-12-12 09:05")
    beat(client, employee, aid, [over(100000)])
    client.post(f"/api/assessments/{aid}/people/{e}/decision", headers=trainer, json={"action": "disqualify", "reason": "checked"})
    assert client.post(f"/api/assessments/{aid}/people/{e}/readmit", headers=trainer).status_code == 409
    assert join(client, employee, aid).json()["attempt"]["status"] == "terminated"
    assert not [a for a in client.get("/api/exam/active", headers=employee).json()["items"] if a["id"] == aid]


def test_old_settings_still_only_warn(client, trainer, employee, freeze):
    """Stored before 2.4.2: no overlay rules, so nothing ends and the black screen stays as it was chosen."""
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**ADV, "mode": "automatic"})
    s = join(client, employee, aid).json()["settings"]
    assert s["overlay"] == {"limit": None, "ends": False, "grace_s": 0} and s["blackout"] is False
    freeze("2026-12-12 09:25")
    r = beat(client, employee, aid, [over(n * 100000) for n in range(12, 1, -1)]).json()
    assert r["attempt"]["overlays"] == 11 and r["attempt"]["status"] == "in_progress"


# --------------------------------------------------------------------------- 2. joining after "Not now"
def test_not_now_then_join_keeps_the_reason_and_tells_the_trainer(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security=ADV)
    freeze("2026-12-12 09:02")
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={"reason": "On a customer call"}).json()["left"] == "released"
    mine = next(a for a in client.get("/api/exam/active", headers=employee).json()["items"] if a["id"] == aid)
    assert mine["declined"] and not mine["locked"] and not mine["joined"]
    row = person(client, trainer, aid, e)
    assert row["status"] == "not_joined" and row["released"]["reason"] == "On a customer call" and row["released"]["joined_at"] is None
    freeze("2026-12-12 09:10")
    with client.websocket_connect("/api/live/ws") as ws:
        ws_auth(ws, trainer)
        r = join(client, employee, aid).json()
        told = until(ws, type="late_join")
        assert told["assessment_id"] == aid and "customer call" in told["reason"]
    assert r["attempt"]["status"] == "in_progress" and r["attempt"]["warnings"] == 0
    row = person(client, trainer, aid, e)
    assert row["released"]["reason"] == "On a customer call" and row["released"]["joined_at"].startswith("2026-12-12T03:40")
    late = [x for x in row["actions"] if x["kind"] == "joined_late"]
    assert len(late) == 1 and "09:02 AM" in late[0]["reason"]
    join(client, employee, aid, tab="tab-two-22")                                     # a refresh is not another late join
    assert len([x for x in person(client, trainer, aid, e)["actions"] if x["kind"] == "joined_late"]) == 1
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    text = client.get(f"/api/assessments/{aid}/report.csv", headers=trainer).content.decode("utf-8-sig")
    assert "On a customer call" in text and "Joined after" in text


def test_late_joiner_gets_no_expired_question(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], n=2, mode="qr", security=ADV, qr_format="single", presentation="standard", scanner="normal")
    client.post(f"/api/exam/{aid}/leave", headers=employee, json={})
    start(client, trainer, aid, 0, 30)
    first = code(client, trainer, aid, 0)
    freeze("2026-12-12 09:01")
    start(client, trainer, aid, 1, 30)
    assert join(client, employee, aid).status_code == 200
    r = open_q(client, employee, first, aid)
    assert r.status_code == 409 and r.json()["reason"] == "time_up"
    assert open_q(client, employee, code(client, trainer, aid, 1), aid).status_code == 200
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert join(client, employee, aid).json()["attempt"]["status"] != "in_progress"


# --------------------------------------------------------------------------- 3. Run Again
def again(client, trainer, aid, **body):
    return client.post(f"/api/assessments/{aid}/run-again", headers=trainer, json=body)


def test_run_again_with_previous_settings(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], mode="qr", security={**STRICT, "overlay_limit": 2}, qr_format="single",
               presentation="standard", scanner="qr_only", publish=False)
    qs = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"]
    client.patch(f"/api/assessments/{aid}/questions/{qs[1]['id']}/duration", headers=trainer, json={"seconds": 77})
    client.post(f"/api/assessments/{aid}/publish", headers=trainer)
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    src = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    new = again(client, trainer, aid).json()
    for k in ("exam_settings", "audience", "delivery", "title", "mode", "description"):
        assert new[k] == src[k], k
    assert [q["time_limit_s"] for q in new["questions"]] == [q["time_limit_s"] for q in src["questions"]] and \
        new["questions"][1]["time_limit_s"] == 77
    strip = [[q["text"], q["explanation"], [(o["text"], o["is_correct"]) for o in q["options"]]] for q in src["questions"]]
    assert strip == [[q["text"], q["explanation"], [(o["text"], o["is_correct"]) for o in q["options"]]] for q in new["questions"]]
    assert new["id"] != aid and new["session_no"] == 2 and new["state"] == "active"
    assert not {q["id"] for q in new["questions"]} & {q["id"] for q in src["questions"]}


def test_run_again_with_changed_settings_never_touches_the_earlier_run(client, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e], mode="qr", security=ADV, n=3)
    join(client, employee, aid)
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    before = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    seen = {}
    for n, (mode, extra, want) in enumerate([
            ("qr", {"qr_format": "single", "presentation": "scan_first", "scanner": "qr_only", "front_camera": True}, "live"),
            ("qr", {"qr_format": "multiple", "scanner": "normal"}, "timed"),
            ("mobile", {"duration_min": 7, "pass_pct": 55}, "self_paced"),
            ("qr", {"qr_format": "single", "presentation": "standard", "scanner": "normal"}, "timed")], 2):
        r = again(client, trainer, aid, title=f"Run number {n}", label=f"Class {n}", mode=mode, delivery="timed",
                  timers=[11, 22, 33], audience={"mode": "people", "values": [i]}, starts_at="2030-01-01T10:00",
                  exam_settings={"security": {**STRICT, "overlay_limit": n}, **extra})
        assert r.status_code == 201, r.text
        new = r.json()
        assert (new["title"], new["session_label"], new["mode"], new["delivery"], new["session_no"]) == \
            (f"Run number {n}", f"Class {n}", mode, want, n)
        assert [q["time_limit_s"] for q in new["questions"]] == [11, 22, 33] and new["state"] == "scheduled"
        assert new["exam_settings"]["security"]["overlay_limit"] == n
        for k, v in extra.items():
            assert new["exam_settings"][k] == v, k
        seen[new["id"]] = new["series_id"]
        client.post(f"/api/assessments/{new['id']}/close", headers=trainer)
    assert len(seen) == 4 and set(seen.values()) == {aid}
    after = client.get(f"/api/assessments/{aid}", headers=trainer).json()
    for k in ("title", "exam_settings", "audience", "delivery", "mode", "questions", "session_label"):
        assert after[k] == before[k], k
    assert person(client, trainer, aid, e)["attempt_id"]
    assert again(client, trainer, aid, timers=[1]).status_code == 422
    assert again(client, trainer, aid, timers=[1, 0, 5]).status_code == 422
    assert again(client, employee, aid).status_code == 403


# --------------------------------------------------------------------------- 4. the three scanners
@pytest.mark.parametrize("fmt", ["single", "multiple"])
@pytest.mark.parametrize("kind", ["normal", "privacy", "qr_only"])
def test_scanner_kinds(client, trainer, employee, fmt, kind):
    e = uid(client, employee)
    aid = make(client, trainer, [e], mode="qr", security=ADV, qr_format=fmt, presentation="standard", scanner=kind)
    assert join(client, employee, aid).json()["settings"]["scanner"] == kind
    act = next(a for a in client.get("/api/exam/active", headers=employee).json()["items"] if a["id"] == aid)
    assert act["scanner"] == kind and act["qr_format"] == fmt
    me = client.get(f"/api/assessments/{aid}/me", headers=employee).text
    # One code per question never shows texts on the phone, whatever the scanner is.
    assert ("Question number" in me) is (kind == "normal" and fmt == "multiple")


def test_default_scanner(client, trainer, employee):
    e = uid(client, employee)
    for extra, want in (({"qr_format": "single"}, "privacy"), ({"qr_format": "single", "scanner": "normal"}, "privacy"),
                        ({"qr_format": "single", "presentation": "standard"}, "privacy"), ({}, "normal")):
        aid = make(client, trainer, [e], mode="qr", security=ADV, publish=False, **extra)
        assert client.get(f"/api/assessments/{aid}", headers=trainer).json()["exam_settings"]["scanner"] == want, extra


# --------------------------------------------------------------------------- 5. scan first, reveal later
def reveal(client, trainer, aid, n):
    return client.post(f"/api/assessments/{aid}/live/reveal", headers=trainer,
                       json={"question_id": live(client, trainer, aid)["questions"][n]["id"]})


def test_scan_first_full_cycle(client, trainer, employee, intern, freeze):
    e, i = uid(client, employee), uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e, i], n=2, **FIRST)
    assert client.get(f"/api/assessments/{aid}", headers=trainer).json()["delivery"] == "live"
    d = live(client, trainer, aid)
    assert all(q["hidden"] and q["text"] is None and q["options"] == [] and q["code"] is None for q in d["questions"])
    start(client, trainer, aid, 0, 30)
    join(client, employee, aid), join(client, intern, aid)
    d = live(client, trainer, aid)
    q = d["questions"][0]
    assert q["phase"] == "scanning" and q["ready"] == 0 and d["enrolled"] == 2 and q["text"] is None and q["closes_at"] is None
    assert "Question number" not in json.dumps(d)
    url = q["code"]["url"]
    freeze("2026-12-12 09:05")                                       # the answering time (30 s) does not run
    assert live(client, trainer, aid)["questions"][0]["code"]["url"] == url            # fixed code
    assert ident(client, employee, url, aid)["valid"]
    r = open_q(client, employee, url, aid)
    body = r.json()
    assert r.status_code == 200 and body["ready"] and body["answer_pass"] is None and "letters" not in body
    assert open_q(client, employee, url, aid).json()["ready"]                         # twice is one
    assert live(client, trainer, aid)["questions"][0]["ready"] == 1
    st = status(client, employee, aid)
    assert st["current"]["ready"] and st["current"]["phase"] == "scanning" and st["answer"] is None
    assert status(client, intern, aid)["current"]["ready"] is False
    assert "Question number" not in client.get(f"/api/assessments/{aid}/me", headers=employee).text

    r = reveal(client, trainer, aid, 0)
    assert r.status_code == 200
    q = r.json()["questions"][0]
    assert q["phase"] == "running" and q["text"] == "Question number 0?" and q["code"] is None and q["remaining_ms"] == 30000
    assert r.json()["questions"][1]["text"] is None
    again = reveal(client, trainer, aid, 0)                          # a second click changes nothing (2.4.4)
    assert again.status_code == 200 and again.json()["questions"][0]["closes_at"] == q["closes_at"]
    # The code is dead for everybody.
    late = open_q(client, intern, url, aid)
    assert late.status_code == 409 and late.json()["reason"] == "scan_closed"
    assert ident(client, intern, url, aid)["valid"] is False
    assert status(client, intern, aid)["answer"] is None
    a = status(client, employee, aid)["answer"]
    assert a["letters"] == ["A", "B", "C"] and a["timing"]["remaining_ms"] == 30000
    assert confirm(client, intern, a["answer_pass"]).status_code == 409                  # someone else's permission
    assert status(client, employee, aid)["answer"]["answer_pass"]                        # a refresh asks again
    assert confirm(client, employee, a["answer_pass"], "B").status_code == 200
    assert confirm(client, employee, a["answer_pass"], "A").json()["reason"] == "duplicate"
    assert status(client, employee, aid)["answer"] is None
    freeze("2026-12-12 09:06")
    assert live(client, trainer, aid)["questions"][0]["phase"] == "ended"
    start(client, trainer, aid, 1, 30)
    url2 = code(client, trainer, aid, 1)
    assert url2 != url and open_q(client, intern, url2, aid).json()["ready"]
    assert open_q(client, intern, url, aid).status_code == 409


def test_scan_first_cannot_be_bypassed(client, trainer, employee, intern, freeze):
    from app.services import question_codes as codes
    from app.database import SessionLocal
    from app.models import Question
    e, i = uid(client, employee), uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e, i], n=2, **FIRST)
    join(client, employee, aid), join(client, intern, aid)
    assert reveal(client, trainer, aid, 0).status_code == 409                            # nothing was scanned yet
    start(client, trainer, aid, 0, 60)
    qid = live(client, trainer, aid)["questions"][0]["id"]
    open_q(client, employee, code(client, trainer, aid, 0), aid)

    def own_pass(user):                                              # as if somebody had obtained a genuine permission
        with SessionLocal() as db:
            at = db.get(Question, qid).scan_opened_at
            return codes.pass_for(user, qid, at, at)
    r = confirm(client, employee, own_pass(e))
    assert r.status_code == 409 and r.json()["reason"] == "not_revealed"                 # before the reveal
    for path in ("live/reveal", "live/start", "live/reset"):
        assert client.post(f"/api/assessments/{aid}/{path}", headers=employee, json={"question_id": qid}).status_code in (403, 423)
    assert client.get(f"/api/assessments/{aid}/live", headers=employee).status_code in (403, 423)
    other = client.post(f"/api/assessments/{aid}/live/start", headers=trainer,
                        json={"question_id": live(client, trainer, aid)["questions"][1]["id"]})
    assert other.status_code == 409 and other.json()["reason"] == "question_running"
    assert client.patch(f"/api/assessments/{aid}/delivery", headers=trainer, json={"delivery": "timed"}).status_code == 409
    reveal(client, trainer, aid, 0)
    r = confirm(client, intern, own_pass(i))
    assert r.status_code == 409 and r.json()["reason"] == "not_scanned"                  # never scanned
    freeze("2026-12-12 09:02")
    assert confirm(client, employee, own_pass(e)).json()["reason"] == "time_up"


@pytest.mark.parametrize("who", ["intern", "employee"])
def test_scan_first_reset_close_and_rescan(client, trainer, request, freeze, who):
    intern = request.getfixturevalue(who)
    e = uid(client, intern)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], n=2, **FIRST)
    join(client, intern, aid)
    start(client, trainer, aid, 0, 60)
    qid, old = live(client, trainer, aid)["questions"][0]["id"], code(client, trainer, aid, 0)
    open_q(client, intern, old, aid)
    assert client.post(f"/api/assessments/{aid}/live/reset", headers=trainer, json={"question_id": qid}).status_code == 200
    freeze("2026-12-12 09:01")
    start(client, trainer, aid, 0, 60)
    q = live(client, trainer, aid)["questions"][0]
    assert q["ready"] == 0 and q["code"]["url"] != old
    assert open_q(client, intern, old, aid).json()["reason"] == "code_expired"
    open_q(client, intern, q["code"]["url"], aid)
    reveal(client, trainer, aid, 0)
    confirm(client, intern, status(client, intern, aid)["answer"]["answer_pass"], "B")
    freeze("2026-12-12 09:05")
    # A rescan the trainer allows replaces the scan: the code no longer exists.
    g = client.post("/api/rescans/grant", headers=trainer, json={"assessment_id": aid, "question_id": qid, "intern_id": e})
    assert g.status_code in (200, 201), g.text
    ans = status(client, intern, aid)["rescan"]["answer"]
    r = confirm(client, intern, ans["answer_pass"], "A")
    assert r.status_code == 200 and r.json()["replaced"] is True
    assert confirm(client, intern, ans["answer_pass"], "C").status_code == 409
    start(client, trainer, aid, 1, 60)
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    d = live(client, trainer, aid)
    assert d["state"] == "ended" and d["questions"][1]["phase"] == "pending" and d["questions"][1]["text"]
    assert client.get(f"/api/assessments/{aid}/results", headers=trainer).json()["submissions"] == 1


# --------------------------------------------------------------------------- 6. the front camera after a scan
@pytest.mark.parametrize("show", [True, False])
def test_releasing_without_the_correct_answers(client, trainer, employee, show):
    e = uid(client, employee)
    aid = make(client, trainer, [e], mode="qr", security=ADV, show_answers=show, qr_format="single")
    join(client, employee, aid)
    start(client, trainer, aid, 0, 60)
    ans = open_q(client, employee, code(client, trainer, aid, 0), aid).json()
    assert confirm(client, employee, ans["answer_pass"], "B").status_code == 200
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert client.post(f"/api/assessments/{aid}/release?released=true", headers=trainer).status_code == 200
    d = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    assert d["questions"][0]["your_answer"]["letter"] == "B"
    assert all(("correct_answer" in q) is show and ("is_correct" in q) is show for q in d["questions"])


def test_front_camera_needs_consent_and_is_only_for_scan_first(client, trainer, employee, intern, freeze):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i], n=2, **FIRST, front_camera=True, camera={"multi_face_s": 2})
    s = join(client, employee, aid).json()
    assert s["settings"]["camera"]["multi_face_s"] == 2 and s["attempt"]["camera_agreed"] is False
    start(client, trainer, aid, 0, 60)
    url = code(client, trainer, aid, 0)
    r = open_q(client, employee, url, aid)
    assert r.status_code == 403 and r.json()["reason"] == "camera_consent"
    assert join(client, employee, aid, camera_consent=True).json()["attempt"]["camera_agreed"] is True
    assert open_q(client, employee, url, aid).json()["ready"]
    assert person(client, trainer, aid, e)["camera"]["state"] == "scanning"
    beat(client, employee, aid, [ev("multi_face", 100, 50, faces=2)], camera={"state": "live", "faces": 2})
    p = person(client, trainer, aid, e)
    assert p["camera"]["state"] == "live" and p["counters"]["multi_face"] == 1
    beat(client, employee, aid, [], camera={"state": "scanning"})                       # switching back is no incident
    assert person(client, trainer, aid, e)["counters"]["camera"] == 0
    assert client.get("/api/exam/ice", headers=employee).status_code == 200
    assert client.get("/api/exam/ice", headers=intern).status_code == 403
    client.post(f"/api/assessments/{aid}/people/{i}/camera-exempt", headers=trainer, json={"exempt": True})
    join(client, intern, aid)
    assert open_q(client, intern, url, aid).json()["ready"]
    assert client.get(f"/api/assessments/{aid}/monitor", headers=trainer).json()["camera_on"] is True
    plain = make(client, trainer, [e], mode="qr", security=ADV, qr_format="single", presentation="standard",
                 front_camera=True, publish=False)
    assert client.get(f"/api/assessments/{plain}", headers=trainer).json()["exam_settings"]["front_camera"] is False


# --------------------------------------------------------------------------- upgrade from 2.4.1
def test_upgrade_from_241(tmp_path):
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path
    db = tmp_path / "old.db"
    root = Path(__file__).resolve().parent.parent
    cmd = [sys.executable, "-c", "from app.database import create_schema; create_schema()"]
    env = {"DATABASE_URL": f"sqlite:///{db}", "APP_ENV": "test", "PATH": "/usr/bin:/bin", "MAIL_PROVIDER": "none", "JWT_SECRET": "x" * 40}
    subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
    c = sqlite3.connect(db)
    c.execute("DROP TABLE question_scans")
    c.execute("ALTER TABLE questions DROP COLUMN scan_opened_at")
    c.execute("INSERT INTO questions (id, assessment_id, position, text, source, time_limit_s, opened_at) VALUES "
              "(1, 1, 0, 'kept', 'manual', 30, '2026-01-01')")
    c.commit()
    c.close()
    subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
    c = sqlite3.connect(db)
    assert c.execute("SELECT text, opened_at, scan_opened_at FROM questions").fetchone() == ("kept", "2026-01-01", None)
    assert c.execute("SELECT count(*) FROM question_scans").fetchone() == (0,)
