"""Secure mobile exams, monitoring, terminations, decisions, reports and the WebSocket."""
import io
import json
import threading

import pytest

from .conftest import login

S = {"duration_min": 30, "pass_pct": 50, "shuffle_questions": True, "shuffle_options": True}


def uid(client, h):
    return client.get("/api/auth/me", headers=h).json()["id"]


def make(client, trainer, people, n=4, security=None, publish=True, mode="mobile", **settings):
    body = {"title": "Safety exam", "mode": mode, "audience": {"mode": "people", "values": people},
            "exam_settings": {**S, "security": security or {"mode": "hybrid", "limit": 3}, **settings},
            "questions": [{"text": f"Question number {i}?", "explanation": f"because-{i}", "options": [
                {"text": f"right {i}", "is_correct": True}, {"text": f"wrong {i}"}, {"text": f"other {i}"}]}
                for i in range(n)]}
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    if publish:
        p = client.post(f"/api/assessments/{r.json()['id']}/publish", headers=trainer)
        assert p.status_code == 200, p.text
    return r.json()["id"]


def join(client, h, aid, tab="tab-one-1", **kw):
    return client.post(f"/api/exam/{aid}/join", headers=h, json={"tab": tab, **kw})


def beat(client, h, aid, events=(), tab="tab-one-1", **kw):
    return client.post(f"/api/exam/{aid}/heartbeat", headers=h, json={"tab": tab, "events": list(events), **kw})


def away(i, ago=8000, dur=6000, kind="page_hidden"):
    return {"uid": f"incident-{i}", "kind": kind, "ago_ms": ago, "duration_ms": dur}


def answer(client, h, aid, paper, right, tab="tab-one-1", upto=None):
    items = []
    for q in paper["questions"][:upto]:
        want = "right" if right else "wrong"
        items.append({"question_id": q["id"], "option_id": next(o["id"] for o in q["options"]
                                                                if o["text"].startswith(want))})
    return client.put(f"/api/exam/{aid}/answers", headers=h, json={"tab": tab, "items": items})


def person(client, trainer, aid, user_id):
    r = client.get(f"/api/assessments/{aid}/monitor/{user_id}", headers=trainer)
    assert r.status_code == 200, r.text
    return r.json()


def test_employee_takes_mobile_exam_without_seeing_the_key(client, trainer, employee, intern):
    e = uid(client, employee)
    aid = make(client, trainer, [e])
    assert client.get(f"/api/exam/{aid}", headers=intern).status_code == 403       # not assigned
    assert join(client, intern, aid).status_code == 403
    assert any(x["id"] == aid for x in client.get("/api/assessments", headers=employee).json())
    intro = client.get(f"/api/exam/{aid}", headers=employee)
    assert "Question number" not in intro.text
    me = client.get(f"/api/assessments/{aid}/me", headers=employee)
    assert me.status_code == 200 and "Question number" not in me.text
    j = join(client, employee, aid)
    assert j.status_code == 200, j.text
    paper = j.json()
    assert len(paper["questions"]) == 4
    for leak in ("is_correct", "because-", "explanation"):
        assert leak not in j.text
    saved = answer(client, employee, aid, paper, True, upto=3)
    assert saved.status_code == 200 and len(saved.json()["saved"]) == 3 and "correct" not in saved.text
    # refresh: same attempt, same order, same deadline, saved answers are back
    again = join(client, employee, aid, tab="tab-two-2").json()
    assert again["attempt"]["id"] == paper["attempt"]["id"]
    assert again["attempt"]["deadline_at"] == paper["attempt"]["deadline_at"]
    assert [q["id"] for q in again["questions"]] == [q["id"] for q in paper["questions"]]
    assert sum(q["option_id"] is not None for q in again["questions"]) == 3
    # the replaced tab can no longer answer
    old = answer(client, employee, aid, paper, False)
    assert old.status_code == 409 and old.json()["reason"] == "other_tab"
    done = client.post(f"/api/exam/{aid}/submit", headers=employee, json={"tab": "tab-two-2"})
    assert done.status_code == 200 and done.json()["attempt"]["status"] == "submitted"
    assert client.post(f"/api/exam/{aid}/submit", headers=employee, json={"tab": "tab-two-2"}).status_code == 409
    assert "questions" not in join(client, employee, aid).json()
    me = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    assert me["score"] is None and me["result"] is None and me["questions"] == []
    # the key cannot be released while the exam is open
    assert client.post(f"/api/assessments/{aid}/release?released=true", headers=trainer).status_code == 409
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert client.post(f"/api/assessments/{aid}/release?released=true", headers=trainer).status_code == 200
    me = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    assert me["result"]["correct"] == 3 and me["result"]["percentage"] == 75 and me["result"]["passed"]
    assert me["questions"][0]["correct_answer"]["text"].startswith("right")
    row = client.get(f"/api/assessments/{aid}/results", headers=trainer).json()["interns"][0]
    assert row["correct"] == 3 and row["rank"] == 1


def test_limit_three_warns_twice_then_locks(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e])
    paper = join(client, employee, aid).json()
    freeze("2026-12-12 09:20")
    answer(client, employee, aid, paper, True, upto=2)
    r = beat(client, employee, aid, [away(1, ago=600000)]).json()
    assert r["attempt"]["switches"] == 1 and r["warnings"][-1]["kind"] == "warning"
    # the same incident again (retry, beacon, reconnect) is not counted twice
    assert beat(client, employee, aid, [away(1, ago=600000)]).json()["attempt"]["switches"] == 1
    # blur + hidden + fullscreen signals of one incident are one switch
    merged = [away("2a", ago=400000, kind="focus_lost"), away("2b", ago=399500)]
    r = beat(client, employee, aid, merged).json()
    assert r["attempt"]["switches"] == 2 and r["warnings"][-1]["kind"] == "final_warning"
    wid = r["warnings"][0]["id"]
    assert client.post(f"/api/exam/{aid}/warnings/{wid}/seen", headers=employee).status_code == 200
    assert wid not in [w["id"] for w in beat(client, employee, aid).json()["warnings"]]
    r = beat(client, employee, aid, [away(3)]).json()
    assert r["attempt"]["status"] == "terminated" and r["attempt"]["end_reason"] == "violation_limit"
    late = answer(client, employee, aid, paper, True)
    assert late.status_code == 409 and late.json()["reason"] == "ended"
    p = person(client, trainer, aid, e)
    assert p["status"] == "terminated_auto" and p["colour"] == "red" and p["result"]["correct"] == 2
    assert p["switches"] == 3 and [x["kind"] for x in p["actions"]] == ["warning", "final_warning", "terminated"]
    assert all("ChatGPT" not in x["label"] for x in p["events"])


def test_open_incident_ends_the_exam_while_away_and_beacon_is_idempotent(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security={"mode": "automatic", "limit": 1})
    paper = join(client, employee, aid).json()
    body = json.dumps({"key": paper["report_key"], "tab": "tab-one-1",
                       "events": [{"uid": "beacon-1", "kind": "page_hidden", "ago_ms": 0}]})
    for _ in range(3):
        assert client.post("/api/exam/report", content=body, headers={"Content-Type": "text/plain"}).status_code == 204
    p = person(client, trainer, aid, e)
    assert p["status"] == "terminated_auto" and p["switches"] == 1 and len(p["events"]) == 1
    bad = json.dumps({"key": "x" * 20, "tab": "tab-one-1", "events": []})
    assert client.post("/api/exam/report", content=bad).status_code == 204       # reveals nothing
    assert client.post("/api/exam/report", content="nonsense").status_code == 422


def test_reload_focus_and_disconnection_are_not_violations(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 10:00")
    aid = make(client, trainer, [e])
    join(client, employee, aid)
    freeze("2026-12-12 10:01")
    r = join(client, employee, aid, tab="tab-two-2", events=[away(1, ago=2000, dur=1500, kind="page_left")]).json()
    assert r["attempt"]["switches"] == 0                                            # a reload
    r = beat(client, employee, aid, [away(2, ago=20000, dur=3000, kind="focus_lost")], tab="tab-two-2").json()
    assert r["attempt"]["switches"] == 0                                            # suspected only
    freeze("2026-12-12 10:06")
    assert beat(client, employee, aid, tab="tab-two-2").json()["attempt"]["switches"] == 0
    p = person(client, trainer, aid, e)
    assert {x["kind"]: x["category"] for x in p["events"]} == {
        "page_reload": "anomaly", "focus_lost": "suspected", "connection_lost": "anomaly"}
    assert p["colour"] == "yellow" and p["status"] == "writing"
    # closing the page and coming back minutes later is a real absence
    freeze("2026-12-12 10:10")
    r = join(client, employee, aid, tab="tab-three", events=[away(9, ago=180000, dur=180000, kind="page_left")]).json()
    assert r["attempt"]["switches"] == 1
    freeze("2026-12-12 10:12")
    assert person(client, trainer, aid, e)["status"] == "disconnected"


def test_time_is_kept_by_the_server(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 11:00")
    aid = make(client, trainer, [e], duration_min=10)
    paper = join(client, employee, aid).json()
    freeze("2026-12-12 11:09")
    answer(client, employee, aid, paper, True, upto=1)
    freeze("2026-12-12 11:10")
    r = answer(client, employee, aid, paper, True)
    assert r.status_code == 409 and r.json()["exam"]["attempt"]["end_reason"] == "time_up"
    p = person(client, trainer, aid, e)
    assert p["result"]["correct"] == 1 and p["time_taken_s"] == 600
    # nobody reconnects at all: reading the dashboard (or the ticker) still submits on time
    aid = make(client, trainer, [e], duration_min=10)
    join(client, employee, aid)
    freeze("2026-12-12 12:00")
    p = person(client, trainer, aid, e)
    assert p["status"] == "completed" and p["end_reason"] == "time_up" and p["time_taken_s"] == 600


def test_security_modes(client, trainer, employee, freeze):
    e = uid(client, employee)
    for mode, limit in (("manual", 2), ("review", 2), ("hybrid", None)):
        freeze("2026-12-12 09:00")
        aid = make(client, trainer, [e], security={"mode": mode, "limit": limit})
        join(client, employee, aid)
        freeze("2026-12-12 09:20")
        r = beat(client, employee, aid, [away(i, ago=100000 * (9 - i)) for i in range(4)]).json()
        assert r["attempt"]["status"] == "in_progress" and r["attempt"]["switches"] == 4 and not r["warnings"], mode
        assert person(client, trainer, aid, e)["limit_reached"] == bool(limit)
    aid = make(client, trainer, [e], security={"mode": "off", "limit": None})
    join(client, employee, aid)
    assert beat(client, employee, aid, [away(1)]).json()["attempt"]["switches"] == 0


def test_manual_warning_termination_and_permissions(client, trainer, employee, intern, admin):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i])
    paper = join(client, employee, aid).json()
    other = join(client, intern, aid).json()
    base = f"/api/assessments/{aid}/people/{e}"
    assert client.post(f"{base}/terminate", headers=employee, json={"reason": "nope"}).status_code == 403
    assert client.post(f"{base}/warn", headers=trainer, json={"message": "Please stay here"}).status_code == 200
    w = beat(client, employee, aid).json()["warnings"]
    assert w[0]["message"] == "Please stay here" and w[0]["by_trainer"]
    assert client.post(f"{base}/terminate", headers=trainer, json={}).status_code == 422
    answer(client, employee, aid, paper, True, upto=2)
    assert client.post(f"{base}/terminate", headers=trainer, json={"reason": "Used a second phone"}).status_code == 200
    assert client.post(f"{base}/terminate", headers=trainer, json={"reason": "again"}).status_code == 409
    r = answer(client, employee, aid, paper, True)
    assert r.status_code == 409 and r.json()["exam"]["attempt"]["end_note"] == "Used a second phone"
    p = person(client, trainer, aid, e)
    assert p["status"] == "terminated_manual" and p["ended_by"] and p["result"]["correct"] == 2
    assert answer(client, intern, aid, other, True).status_code == 200              # nobody else is affected
    # another trainer's assessment is not accessible
    mine = make(client, admin, [e])
    assert client.get(f"/api/assessments/{mine}/monitor", headers=trainer).status_code == 403
    # ending everything submits the rest with their saved answers
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    p = person(client, trainer, aid, i)
    assert p["status"] == "completed" and p["end_reason"] == "assessment_ended" and p["result"]["correct"] == 4


def test_disqualify_restore_and_statistics(client, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i], negative_marks=0.5)
    answer(client, employee, aid, join(client, employee, aid).json(), True)
    answer(client, intern, aid, join(client, intern, aid).json(), False, upto=2)
    d = f"/api/assessments/{aid}/people/{e}/decision"
    assert client.post(d, headers=trainer, json={"action": "disqualify", "reason": "x"}).status_code == 409   # running
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    m = client.get(f"/api/assessments/{aid}/monitor", headers=trainer).json()
    assert m["official"]["average_marks"] == 1.5 and m["official"]["lowest"] == -1 and m["official"]["passed"] == 1
    assert client.post(d, headers=trainer, json={"action": "disqualify"}).status_code == 422                 # reason
    assert client.post(d, headers=trainer, json={"action": "disqualify", "reason": "Confirmed copying"}).status_code == 200
    m = client.get(f"/api/assessments/{aid}/monitor", headers=trainer).json()
    row = next(p for p in m["people"] if p["user_id"] == e)
    assert row["decision"] == "disqualified" and row["rank"] is None and row["result"]["marks"] == 4      # kept
    assert next(p for p in m["people"] if p["user_id"] == i)["rank"] == 1
    assert m["official"] | {"valid_results": 1, "average_marks": -1, "passed": 0, "disqualified": 1} == m["official"]
    res = client.get(f"/api/assessments/{aid}/results", headers=trainer).json()
    assert res["average_score_pct"] == 0 and res["submissions"] == 6
    client.post(f"/api/assessments/{aid}/release?released=true", headers=trainer)
    me = client.get(f"/api/assessments/{aid}/me", headers=employee).json()
    assert me["disqualified"]["reason"] == "Confirmed copying" and me["result"] is None
    mine = next(x for x in client.get("/api/assessments/my-results", headers=employee).json() if x["id"] == aid)
    assert mine["disqualified"] and mine["score"] is None
    for action, code in (("approve", 409), ("restore", 200), ("flag", 200), ("approve", 200)):
        assert client.post(d, headers=trainer, json={"action": action}).status_code == code, action
    p = person(client, trainer, aid, e)
    assert p["rank"] == 1 and [x["kind"] for x in p["actions"]] == ["disqualified", "restored", "flagged", "approved"]
    assert all(x["by"] and x["at"] for x in p["actions"])


def test_reports(client, trainer, employee, intern):
    from openpyxl import load_workbook
    from pypdf import PdfReader
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i])
    answer(client, employee, aid, join(client, employee, aid).json(), True)
    beat(client, employee, aid, [away(1)])
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    client.post(f"/api/assessments/{aid}/people/{e}/decision", headers=trainer,
                json={"action": "disqualify", "reason": "=HYPERLINK(1)"})
    assert client.get(f"/api/assessments/{aid}/report.pdf", headers=employee).status_code == 403
    c = client.get(f"/api/assessments/{aid}/report.csv", headers=trainer).content.decode("utf-8-sig")
    assert "Violation timeline" in c and "Absent" in c and "Disqualified" in c and "'=HYPERLINK(1)" in c
    wb = load_workbook(io.BytesIO(client.get(f"/api/assessments/{aid}/report.xlsx", headers=trainer).content))
    assert wb.sheetnames == ["Summary", "Results", "Violation timeline"]
    ws = wb["Results"]
    head = [x.value for x in ws[1]]
    row = next(r for r in ws.iter_rows(min_row=2, values_only=True) if r[head.index("Final status")] == "Disqualified")
    assert row[head.index("Original marks")] == 4 and not row[head.index("Official marks")]
    for path in (f"/api/assessments/{aid}/report.pdf", f"/api/assessments/{aid}/people/{e}/report.pdf"):
        r = client.get(path, headers=trainer)
        text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
        assert r.headers["content-type"] == "application/pdf" and "Safety exam" in text and "Disqualified" in text


def test_no_revisit_and_mobile_only(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], allow_revisit=False, mobile_only=True)
    r = client.post(f"/api/exam/{aid}/join", headers={**employee, "User-Agent": "Mozilla/5.0 (Windows NT 10.0)"},
                    json={"tab": "tab-one-1"})
    assert r.status_code == 403 and r.json()["reason"] == "mobile_only"
    phone = {**employee, "User-Agent": "Mozilla/5.0 (Linux; Android 15) Chrome/140 Mobile Safari/537.36"}
    paper = join(client, phone, aid).json()
    q = paper["questions"][0]
    put = lambda oid, final: client.put(f"/api/exam/{aid}/answers", headers=employee, json={  # noqa: E731
        "tab": "tab-one-1", "items": [{"question_id": q["id"], "option_id": oid, "final": final}]}).json()
    assert put(q["options"][0]["id"], True)["saved"] == [q["id"]]
    r = put(q["options"][1]["id"], True)
    assert r["rejected"][0]["reason"] == "locked" and r["rejected"][0]["option_id"] == q["options"][0]["id"]
    foreign = client.put(f"/api/exam/{aid}/answers", headers=employee, json={
        "tab": "tab-one-1", "items": [{"question_id": 999999, "option_id": 1}]}).json()
    assert foreign["rejected"][0]["reason"] == "not_in_assessment"


def test_parallel_joins_and_violations(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e])
    codes, ids = [], []

    def go(fn):
        ts = [threading.Thread(target=fn, args=(k,)) for k in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]

    def j(_):
        r = join(client, employee, aid)
        codes.append(r.status_code)
        ids.append(r.json().get("attempt", {}).get("id"))
    go(j)
    assert set(codes) == {200} and len(set(ids)) == 1
    out = []
    go(lambda k: out.append(beat(client, employee, aid, [away("same", ago=60000)]).status_code))
    assert set(out) == {200} and person(client, trainer, aid, e)["switches"] == 1
    out.clear()
    go(lambda k: out.append(client.post(f"/api/assessments/{aid}/people/{e}/terminate", headers=trainer,
                                        json={"reason": "parallel"}).status_code))
    assert sorted(out) == [200] + [409] * 7
    assert [x["kind"] for x in person(client, trainer, aid, e)["actions"]].count("terminated") == 1


def test_qr_mode_terminated_person_cannot_scan(client, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i], mode="qr", security={"mode": "hybrid", "limit": 3})
    qs = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"]
    scan = lambda h, q: client.post("/api/assessments/scan", headers=h, json={  # noqa: E731
        "qr_payload": q["options"][0]["qr_url"]})
    assert scan(employee, qs[0]).status_code == 200                                 # employees can be assigned
    assert join(client, employee, aid).json().get("questions") is None
    assert client.post(f"/api/assessments/{aid}/people/{e}/terminate", headers=trainer,
                       json={"reason": "Left the room"}).status_code == 200
    r = scan(employee, qs[1])
    assert r.status_code == 409 and r.json()["reason"] == "terminated"
    assert scan(intern, qs[1]).status_code == 200
    again = scan(intern, qs[1])
    assert again.status_code == 409 and again.json()["reason"] == "duplicate"       # first answer stays final
    # a mobile exam's hidden QR tokens cannot be used to answer outside the exam
    mob = make(client, trainer, [i])
    q = client.get(f"/api/assessments/{mob}", headers=trainer).json()["questions"][0]
    assert scan(intern, q).json()["reason"] == "mobile_mode"


def test_websocket_auth_start_and_watch(client, trainer, employee, intern):
    e = uid(client, employee)
    tok = lambda h: h["Authorization"].split()[1]  # noqa: E731
    from starlette.websockets import WebSocketDisconnect
    with client.websocket_connect("/api/live/ws") as ws:
        ws.send_json({"type": "auth", "token": "forged"})
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_json()
        assert err.value.code == 4401
    with client.websocket_connect("/api/live/ws") as emp, client.websocket_connect("/api/live/ws") as out, \
            client.websocket_connect("/api/live/ws") as tr:
        for ws, h in ((emp, employee), (out, intern), (tr, trainer)):
            ws.send_json({"type": "auth", "token": tok(h)})
            assert ws.receive_json()["type"] == "hello"
        aid = make(client, trainer, [e])
        m = emp.receive_json()
        assert m["type"] == "assessment_started" and m["assessment"]["path"] == f"/assessments/{aid}/exam"
        out.send_json({"type": "watch", "assessment_id": aid})                       # not allowed: ignored
        out.send_json({"type": "ping"})
        assert out.receive_json()["type"] == "pong"                                   # and never told about the exam
        tr.send_json({"type": "watch", "assessment_id": aid})
        assert tr.receive_json()["type"] == "watching"
        join(client, employee, aid)
        assert tr.receive_json()["what"] == "joined"
        beat(client, employee, aid, [away(1)])
        assert tr.receive_json()["what"] == "violation" and emp.receive_json()["what"] == "warning"
    # someone who signs in after the start is told straight away
    with client.websocket_connect("/api/live/ws") as late:
        late.send_json({"type": "auth", "token": tok(employee)})
        assert aid in [x["id"] for x in late.receive_json()["active"]]
    assert aid not in [x["id"] for x in client.get("/api/exam/active", headers=intern).json()["items"]]


def test_old_assessments_behave_as_before(client, trainer, intern):
    r = client.post("/api/assessments", headers=trainer, json={"title": "Legacy", "questions": [
        {"text": "Which?", "options": [{"text": "a", "is_correct": True}, {"text": "b"}]}]}).json()
    assert r["mode"] == "qr" and r["exam_settings"]["security"]["mode"] == "off"
    client.post(f"/api/assessments/{r['id']}/publish", headers=trainer)
    assert r["id"] not in [x["id"] for x in client.get("/api/exam/active", headers=intern).json()["items"]]
    scan = client.post("/api/assessments/scan", headers=intern,
                       json={"qr_payload": r["questions"][0]["options"][0]["qr_url"]})
    assert scan.status_code == 200


def test_retention(client, trainer, employee):
    from datetime import timedelta

    from app.database import SessionLocal
    from app.models import AssessmentAttempt, utcnow
    from app.services.support_retention import purge_proctoring
    e = uid(client, employee)
    aid = make(client, trainer, [e])
    join(client, employee, aid)
    beat(client, employee, aid, [away(1)])
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    with SessionLocal() as db:
        db.query(AssessmentAttempt).filter_by(assessment_id=aid).update({"finished_at": utcnow() - timedelta(days=200)})
        db.commit()
        assert purge_proctoring(db) >= 1
        db.commit()
    p = person(client, trainer, aid, e)
    assert p["events"] == [] and p["switches"] == 1 and len(p["actions"]) == 1


def test_publish_needs_verified_answers(client, trainer):
    q = lambda check, correct: {"text": "Imported?", "source": "pdf_import", "answer_check": check, "options": [  # noqa: E731
        {"text": "a", "is_correct": correct}, {"text": "b"}]}
    for check, correct, ok in (("missing", False, False), ("ai_unverified", True, False), ("verified", True, True)):
        r = client.post("/api/assessments", headers=trainer, json={"title": "Import", "questions": [q(check, correct)]})
        assert r.status_code == 201, r.text
        p = client.post(f"/api/assessments/{r.json()['id']}/publish", headers=trainer)
        assert p.status_code == (200 if ok else 422)
    assert client.post("/api/assessments", headers=trainer, json={
        "title": "Import", "questions": [q(None, False)]}).status_code == 422
