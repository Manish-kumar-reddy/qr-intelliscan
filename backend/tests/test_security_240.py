"""Release 2.4.0: security levels, staying inside the assessment, separate incident counters, groups, fixed participant
lists, the live camera's access rules and the new report columns."""
import io
import json
import uuid

import pytest

from .conftest import login
from .test_exam import answer, away, beat, join, make, person, uid

ADV = {"mode": "hybrid", "limit": 3, "level": "advanced"}
CAM = {"mode": "hybrid", "limit": 3, "level": "proctored"}


@pytest.fixture(autouse=True)
def _close_assessments(client, admin):
    """A locked assessment left open would keep the demo accounts locked in the next test."""
    yield
    for a in client.get("/api/assessments", headers=admin).json():
        if a["state"] == "active":
            client.post(f"/api/assessments/{a['id']}/close", headers=admin)


def ev(kind, ago=8000, dur=2000, **detail):
    return {"uid": f"x{uuid.uuid4().hex}", "kind": kind, "ago_ms": ago, "duration_ms": dur, "detail": detail or None}


def scan(client, h, trainer, aid, n=0, right=True):
    q = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"][n]
    o = next(o for o in q["options"] if o["is_correct"] is right)
    return client.post("/api/assessments/scan", headers=h, json={"qr_payload": o["qr_url"]})


# --------------------------------------------------------------------------- staying inside
def test_old_settings_have_no_lock(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e])
    s = join(client, employee, aid).json()["settings"]
    assert s["level"] == "basic" and s["locked"] is False and s["blackout"] is False and s["camera"] is None
    assert client.get("/api/company", headers=employee).status_code == 200


def test_rest_of_the_api_is_closed_until_finished(client, trainer, employee, intern):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV)
    mine = next(x for x in client.get("/api/exam/active", headers=employee).json()["items"] if x["id"] == aid)
    assert mine["locked"] and not mine["joined"]
    assert client.get("/api/exam/active", headers=intern).json()["items"] == []
    assert client.get("/api/company", headers=employee).status_code == 423          # from the start, also before joining
    paper = join(client, employee, aid).json()
    r = client.get("/api/company", headers=employee)
    assert r.status_code == 423 and r.json()["reason"] == "assessment_locked" and r.json()["path"].endswith("/exam")
    assert client.get("/api/company", headers=intern).status_code == 200                      # nobody else is affected
    assert client.get("/api/auth/me", headers=employee).status_code == 200
    assert answer(client, employee, aid, paper, True).status_code == 200
    assert client.post(f"/api/exam/{aid}/submit", headers=employee, json={"tab": "tab-one-1"}).status_code == 200
    assert client.get("/api/company", headers=employee).status_code == 200


def test_qr_lock_allows_only_the_scanner_and_its_own_assessment(client, trainer, employee, intern):
    e = uid(client, employee)
    other = make(client, trainer, [e], mode="qr")
    aid = make(client, trainer, [e], mode="qr", security=ADV)
    get = lambda path, h=employee: client.get(path, headers=h).status_code
    for joined in (False, True):                                        # an old page that never opens the scanner gains nothing
        if joined:
            join(client, employee, aid)
        for path in ("/api/assessments", "/api/assessments/my-results", f"/api/assessments/{other}/me", "/api/rooms",
                     f"/api/assessments/{aid}x/me"):
            assert get(path) == 423, (joined, path)
        assert get(f"/api/assessments/{aid}/me") == 200 and get("/api/auth/me") == 200 and get("/api/exam/active") == 200
    assert get("/api/assessments", intern) == 200 and get("/api/assessments", trainer) == 200
    assert scan(client, employee, trainer, aid).status_code == 200
    assert scan(client, employee, trainer, aid, right=False).status_code == 409                  # first answer stays
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={"reason": "Feeling unwell"}).status_code == 200
    assert get("/api/assessments") == 200


def test_emergency_exit_before_starting_releases(client, trainer, employee):
    aid = make(client, trainer, [uid(client, employee)], mode="qr", security=ADV)
    assert client.get("/api/company", headers=employee).status_code == 423
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={}).status_code == 200
    assert client.get("/api/company", headers=employee).status_code == 200


def test_termination_and_closing_open_the_website_again(client, trainer, employee):
    e = uid(client, employee)
    for end in ("terminate", "close"):
        aid = make(client, trainer, [e], security=ADV)
        join(client, employee, aid)
        assert client.get("/api/company", headers=employee).status_code == 423
        url = f"/api/assessments/{aid}/people/{e}/terminate" if end == "terminate" else f"/api/assessments/{aid}/close"
        assert client.post(url, headers=trainer, json={"reason": "Test is over"}).status_code == 200
        assert client.get("/api/company", headers=employee).status_code == 200


def test_second_assessment_cannot_run_beside_a_locked_one(client, trainer, employee):
    e = uid(client, employee)
    a, b = make(client, trainer, [e], security=ADV), make(client, trainer, [e], security=ADV)
    c = make(client, trainer, [e], security=ADV, mode="qr")
    assert join(client, employee, a).status_code == 200
    r = join(client, employee, b)
    assert r.status_code == 409 and r.json()["reason"] == "other_assessment" and r.json()["assessment_id"] == a
    assert scan(client, employee, trainer, c).json()["reason"] == "other_assessment"
    client.post(f"/api/exam/{a}/submit", headers=employee, json={"tab": "tab-one-1"})
    assert join(client, employee, b).status_code == 200


def test_emergency_exit_mobile_keeps_answers(client, trainer, employee, admin):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV)
    paper = join(client, employee, aid).json()
    answer(client, employee, aid, paper, True, upto=3)
    r = client.post(f"/api/exam/{aid}/leave", headers=employee, json={"reason": "Family emergency"})
    assert r.status_code == 200 and r.json()["attempt"]["end_reason"] == "left_early"
    p = person(client, trainer, aid, e)
    assert p["status"] == "left" and p["result"]["correct"] == 3 and p["end_note"] == "Family emergency"
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={}).status_code == 409
    assert client.get("/api/company", headers=employee).status_code == 200
    log = json.dumps(client.get("/api/activity", headers=admin).json())
    assert "emergency exit" in log
    assert client.post(f"/api/assessments/{aid}/people/{e}/readmit", headers=trainer).status_code == 409


def test_emergency_exit_qr_and_readmission(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV, mode="qr")
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={}).json()["left"] == "released"
    me = next(x for x in client.get("/api/exam/active", headers=employee).json()["items"] if x["id"] == aid)
    assert me["locked"] is False                                       # did not start: not forced back
    assert join(client, employee, aid).status_code == 200              # but may still begin
    beat(client, employee, aid, [away(1)])
    assert scan(client, employee, trainer, aid).status_code == 200
    assert client.post(f"/api/exam/{aid}/leave", headers=employee, json={}).json()["left"] == "left"
    assert scan(client, employee, trainer, aid, 1).json()["reason"] == "left"
    assert client.post(f"/api/assessments/{aid}/people/{e}/readmit", headers=employee).status_code == 403
    assert client.post(f"/api/assessments/{aid}/people/{e}/readmit", headers=trainer).status_code == 200
    r = join(client, employee, aid).json()
    assert r["attempt"]["switches"] == 1                               # the count survives
    assert scan(client, employee, trainer, aid, 1).status_code == 200


# --------------------------------------------------------------------------- QR Live monitoring
def test_qr_counts_survive_questions_and_termination_stops_scanning(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**ADV, "mode": "automatic"}, mode="qr", n=4)
    join(client, employee, aid)
    freeze("2026-12-12 09:20")
    assert beat(client, employee, aid, [away(1, ago=900000)]).json()["warnings"][0]["kind"] == "warning"
    assert scan(client, employee, trainer, aid, 0).status_code == 200
    assert scan(client, employee, trainer, aid, 0, False).status_code == 409                  # first answer is final
    assert beat(client, employee, aid, [away(2, ago=600000)]).json()["attempt"]["switches"] == 2
    assert join(client, employee, aid, tab="tab-after-refresh").json()["attempt"]["switches"] == 2
    r = beat(client, employee, aid, [away(3, ago=300000)], tab="tab-after-refresh").json()
    assert r["attempt"]["end_reason"] == "violation_limit"
    assert scan(client, employee, trainer, aid, 1).json()["reason"] == "terminated"


def test_qr_monitoring_stops_when_everything_is_answered(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV, mode="qr", n=2)
    join(client, employee, aid)
    for n in range(2):
        assert scan(client, employee, trainer, aid, n).status_code == 200
    assert beat(client, employee, aid, [away(1)]).json()["attempt"]["switches"] == 0
    assert client.get("/api/company", headers=employee).status_code == 200                   # released


# --------------------------------------------------------------------------- separate counters
def test_overlay_is_suspected_warned_once_and_never_ends_the_attempt(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**ADV, "mode": "automatic", "limit": 1})
    join(client, employee, aid)
    freeze("2026-12-12 09:20")
    # split screen: lost focus and a smaller page belong together
    r = beat(client, employee, aid, [ev("focus_lost", 600000), ev("viewport_reduced", 599000, size_pct=48)]).json()
    assert r["attempt"]["counters"]["overlay"] == 1 and r["attempt"]["switches"] == 0
    assert len(r["warnings"]) == 1 and "may have covered" in r["warnings"][0]["message"]
    r = beat(client, employee, aid, [ev("focus_lost", 500000), ev("focus_lost", 300000)]).json()
    assert r["attempt"]["counters"]["overlay"] == 3 and r["attempt"]["status"] == "in_progress"
    assert len(r["warnings"]) == 1                                     # not repeated within 20 seconds
    p = person(client, trainer, aid, e)
    assert p["colour"] == "yellow" and {x["category"] for x in p["events"]} == {"suspected", "anomaly"}


def test_lost_focus_that_becomes_a_switch_is_counted_only_as_a_switch(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV)
    join(client, employee, aid)
    first = ev("focus_lost", 400, 0)
    beat(client, employee, aid, [first])
    r = beat(client, employee, aid, [ev("page_hidden", 300, 200)]).json()
    assert r["attempt"]["switches"] == 1 and r["attempt"]["counters"]["overlay"] == 0


def test_blocked_navigation_has_its_own_counter(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV)
    join(client, employee, aid)
    r = beat(client, employee, aid, [ev("nav_blocked", 100, 0, path="/attendance")]).json()
    assert r["attempt"]["counters"]["navigation"] == 1 and r["attempt"]["switches"] == 0
    assert person(client, trainer, aid, e)["events"][0]["details"] == {"path": "/attendance"}
    bad = {**ev("nav_blocked"), "detail": {"path": "/x?token=secret"}}
    assert beat(client, employee, aid, [bad]).status_code == 422       # no query strings, no free text


def test_silence_is_a_network_interruption_not_a_violation(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**ADV, "mode": "automatic", "limit": 1})
    join(client, employee, aid)
    freeze("2026-12-12 09:05")
    r = beat(client, employee, aid).json()["attempt"]
    assert (r["counters"]["network"], r["switches"], r["status"]) == (1, 0, "in_progress")
    freeze("2026-12-12 09:10")
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert person(client, trainer, aid, e)["counters"]["network"] == 2  # ended while silent: said so


# --------------------------------------------------------------------------- live camera
def test_camera_needs_consent_or_an_exemption(client, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i], security=CAM)
    assert join(client, employee, aid).json()["reason"] == "camera_consent"
    r = join(client, employee, aid, camera_consent=True).json()
    assert r["settings"]["camera"]["no_face_s"] == 10 and "questions" in r
    assert client.post(f"/api/assessments/{aid}/people/{i}/camera-exempt", headers=intern,
                       json={"exempt": True}).status_code == 403
    assert client.post(f"/api/assessments/{aid}/people/{i}/camera-exempt", headers=trainer,
                       json={"exempt": True, "reason": "Broken camera"}).status_code == 200
    assert join(client, intern, aid).json()["camera_exempt"] is True
    ice = client.get("/api/exam/ice", headers=employee).json()
    assert ice["relay"] is False and ice["ice_servers"][0]["urls"]


def test_camera_is_for_mobile_exams_only(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=CAM, mode="qr")
    r = join(client, employee, aid).json()
    assert r["settings"]["camera"] is None and r["settings"]["locked"] is True
    assert beat(client, employee, aid, [ev("multi_face", faces=2)]).json()["attempt"]["counters"] == {}
    assert client.get("/api/exam/ice", headers=employee).status_code == 403


def test_face_events_warn_once_cool_down_and_never_terminate(client, trainer, employee, freeze):
    e = uid(client, employee)
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [e], security={**CAM, "mode": "automatic", "limit": 1},
               camera={"max_warnings": 2, "action": "automatic", "cooldown_s": 30})
    join(client, employee, aid, camera_consent=True)
    freeze("2026-12-12 09:20")
    r = beat(client, employee, aid, [ev("multi_face", 600000, 5000, faces=2)], camera={"state": "live", "faces": 2}).json()
    assert r["warnings"][0]["message"].startswith("Multiple faces detected. Please ensure that you are alone")
    # 20 s later: still the same incident; the highest number of faces is kept
    r = beat(client, employee, aid, [ev("multi_face", 575000, 4000, faces=3)]).json()
    assert r["attempt"]["counters"]["multi_face"] == 1
    r = beat(client, employee, aid, [ev("multi_face", 400000, 4000, faces=2), ev("no_face", 300000, 12000),
                                     ev("no_face", 100000, 12000), ev("camera_obstructed", 50000, 9000)]).json()
    c = r["attempt"]["counters"]
    assert (c["multi_face"], c["no_face"], c["obstructed"]) == (2, 2, 1)
    assert r["attempt"]["status"] == "in_progress" and r["attempt"]["switches"] == 0
    p = person(client, trainer, aid, e)
    assert p["colour"] == "red" and p["camera"]["limit_reached"] and p["decision"] == "none"
    assert p["camera"]["state"] == "live" and p["camera"]["faces"] == 2 and next(x for x in p["events"] if x["kind"] == "multi_face")["details"]["faces"] == 3


def test_only_confirmed_camera_interruptions_can_end_automatically(client, trainer, employee, freeze):
    e = uid(client, employee)
    for action, status in (("manual", "in_progress"), ("automatic", "terminated")):
        freeze("2026-12-12 09:00")
        aid = make(client, trainer, [e], security={**CAM, "mode": "automatic"},
                   camera={"max_warnings": 2, "action": action})
        join(client, employee, aid, camera_consent=True)
        freeze("2026-12-12 09:20")
        beat(client, employee, aid, [ev("camera_interrupted", 600000, 15000, reason="ended")])
        r = beat(client, employee, aid, [ev("camera_interrupted", 300000, 15000, reason="muted")]).json()["attempt"]
        assert r["status"] == status
        if status == "terminated":
            assert r["end_reason"] == "camera_limit"
        client.post(f"/api/assessments/{aid}/close", headers=trainer)


def test_review_one_event(client, trainer, employee):
    e = uid(client, employee)
    aid = make(client, trainer, [e], security=ADV)
    join(client, employee, aid)
    beat(client, employee, aid, [away(1)])
    x = person(client, trainer, aid, e)["events"][0]
    url = f"/api/assessments/{aid}/events/{x['id']}/review"
    assert client.post(url, headers=employee, json={"review": "dismissed"}).status_code in (403, 423)
    assert client.post(url, headers=trainer, json={"review": "dismissed"}).json()["review"] == "dismissed"
    p = person(client, trainer, aid, e)
    assert p["events"][0]["review"] == "dismissed" and p["switches"] == 1                     # the record stays


def ws_auth(ws, h):
    ws.send_json({"type": "auth", "token": h["Authorization"].split()[1]})
    assert ws.receive_json()["type"] == "hello"


def until(ws, **want):
    for _ in range(30):
        m = ws.receive_json()
        if all(m.get(k) == v for k, v in want.items()):
            return m
    raise AssertionError(f"never received {want}")


def sync(ws):
    """Everything sent before this has been handled, and nothing else arrived."""
    ws.send_json({"type": "ping"})
    seen = []
    while (m := ws.receive_json())["type"] != "pong":
        seen.append(m)
    return seen


def test_camera_signalling_is_only_for_the_authorised_trainer(client, trainer, admin, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    aid = make(client, trainer, [e, i], security=CAM)
    join(client, employee, aid, camera_consent=True)
    name = "t" + uuid.uuid4().hex[:8]
    client.post("/api/users", headers=admin, json={"username": name, "full_name": "Other Trainer", "role": "trainer",
                                                   "password": "Passw0rd99x"})
    other = client.post("/api/auth/login", json={"username": name, "password": "Passw0rd99x"}).json()
    view = {"type": "rtc", "assessment_id": aid, "user_id": e, "op": "view"}
    with client.websocket_connect("/api/live/ws") as phone, client.websocket_connect("/api/live/ws") as tr, \
            client.websocket_connect("/api/live/ws") as spy:
        ws_auth(phone, employee)
        ws_auth(tr, trainer)
        ws_auth(spy, intern)
        tr.send_json({"type": "watch", "assessment_id": aid})
        until(tr, type="watching")
        tr.send_json(view)
        until(tr, op="offline")                                         # not filming yet
        phone.send_json({"type": "camera", "assessment_id": aid, "on": True})
        assert until(tr, type="camera")["on"] is True
        # an intern, even one in the same exam, can neither watch nor film in another person's name
        spy.send_json(view)
        spy.send_json({"type": "watch", "assessment_id": aid})
        spy.send_json({"type": "camera", "assessment_id": aid, "on": True})                    # has not joined
        assert sync(spy) == [] and sync(phone) == []
        tr.send_json(view)
        req = until(phone, type="rtc", op="view")
        phone.send_json({"type": "rtc", "assessment_id": aid, "op": "offer", "viewer": req["viewer"], "sdp": "v=0 " + "x" * 9000})
        assert until(tr, type="rtc", op="offer")["user_id"] == e
        tr.send_json({**view, "op": "answer", "sdp": "v=0 answer"})
        assert until(phone, type="rtc", op="answer")["viewer"] == req["viewer"]
        # only known quality names reach the phone; anything else is the smallest picture
        for sent, got in [("1080", "1080"), ("720", "720"), ("480", "480"), ("360", "360"), ("high", "high"), ("4320", "low"),
                          (1080, "low"), (["1080"], "low"), ({"a": 1}, "low"), (None, "low")]:
            tr.send_json({**view, "op": "quality", "quality": sent})
            assert until(phone, type="rtc", op="quality")["quality"] == got
        phone.send_json({"type": "rtc", "assessment_id": aid, "op": "frame", "viewer": req["viewer"], "jpeg": "javascript:x"})
        phone.send_json({"type": "rtc", "assessment_id": aid, "op": "offer", "viewer": "made-up", "sdp": "x"})
        sync(phone)
        assert [m for m in sync(tr) if m["type"] == "rtc"] == []
        # ending the attempt ends the right to watch at once
        client.post(f"/api/assessments/{aid}/people/{e}/terminate", headers=trainer, json={"reason": "Finished"})
        assert until(tr, type="camera")["on"] is False
        until(phone, type="attempt", what="ended")
        phone.send_json({"type": "camera", "assessment_id": aid, "on": True})
        phone.send_json({"type": "rtc", "assessment_id": aid, "op": "frame", "viewer": req["viewer"],
                         "jpeg": "data:image/jpeg;base64,AAAA"})
        sync(phone)
        assert [m for m in sync(tr) if m["type"] in ("rtc", "camera")] == []
    if "access_token" in other:
        h = {"Authorization": "Bearer " + other["access_token"]}
        assert client.get(f"/api/assessments/{aid}/monitor", headers=h).status_code in (403, 404)


# --------------------------------------------------------------------------- groups
def group(client, h, name=None, **kw):
    r = client.post("/api/groups", headers=h, json={"name": name or f"Batch {uuid.uuid4().hex[:6]}", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_groups_crud_and_ownership(client, admin, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    g = group(client, trainer, "Python Morning", description="Daily 9 AM")
    assert g["trainer_id"] == uid(client, trainer) and g["members"] == 0
    assert client.post("/api/groups", headers=trainer, json={"name": " python  morning "}).status_code == 409
    r = client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": [e, i, i, uid(client, admin)]})
    assert (r.json()["added"], r.json()["invalid"]) == (2, 1)
    r = client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": [e]}).json()
    assert r["already"] == 1 and r["members"] == 2 and r["employees"] == 1
    for h in (employee, intern):
        assert client.get("/api/groups", headers=h).status_code == 403
    private = group(client, admin)                                       # no trainer: administrators only
    assert client.get(f"/api/groups/{private['id']}", headers=trainer).status_code == 404
    assert private["id"] not in [x["id"] for x in client.get("/api/groups", headers=trainer).json()]
    assert g["id"] in [x["id"] for x in client.get("/api/groups", headers=admin).json()]
    r = client.post(f"/api/groups/{g['id']}/archive?archived=true", headers=trainer).json()
    assert r["status"] == "archived"
    assert client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": [e]}).status_code == 409
    assert client.post(f"/api/groups/{g['id']}/archive?archived=false", headers=trainer).json()["members"] == 2
    r = client.post(f"/api/groups/{g['id']}/members/remove", headers=trainer, json={"user_ids": [i]}).json()
    assert r["removed"] == 1 and [p["id"] for p in r["people"]] == [e]
    found = client.get(f"/api/groups/people?group_id={g['id']}", headers=trainer).json()
    assert i in [p["id"] for p in found] and e not in [p["id"] for p in found]
    assert client.get("/api/groups/people?q=100%25", headers=trainer).json() == []


def test_group_import_previews_then_adds_existing_accounts_only(client, trainer, employee):
    g = group(client, trainer)
    data = "Username,Name\nemployee,Somebody\nnobody-here,X\nEMPLOYEE,again\n"
    url = f"/api/groups/{g['id']}/import"
    r = client.post(url, headers=trainer, files={"file": ("list.csv", data)}).json()
    assert r["matched"] == 1 and r["unknown"] == [{"row": 3, "value": "nobody-here"}] and not r["imported"]
    assert client.get(f"/api/groups/{g['id']}", headers=trainer).json()["members"] == 0
    from openpyxl import Workbook
    wb, buf = Workbook(), io.BytesIO()
    for row in (["Username"], ["employee"]):
        wb.active.append(row)
    wb.save(buf)
    r = client.post(url, headers=trainer, data={"dry_run": "false"}, files={"file": ("list.xlsx", buf.getvalue())}).json()
    assert r["imported"] and r["added"] == 1
    assert client.post(url, headers=trainer, files={"file": ("x.csv", "Name\nA\n")}).status_code == 422


def test_combined_audience_is_unique_fixed_and_enforced(client, admin, trainer, employee, intern):
    e, i = uid(client, employee), uid(client, intern)
    a, b = group(client, trainer), group(client, trainer)
    for g, ids in ((a, [e, i]), (b, [e])):
        client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": ids})
    aud = {"mode": "custom", "groups": [a["id"], b["id"]], "people": [e]}
    r = client.post("/api/assessment-audience/preview", headers=trainer, json=aud).json()
    assert r["count"] == 2 and r["duplicates"] == 2 and r["employees"] == 1 and len(r["people"]) == 2
    r = client.post("/api/assessment-audience/preview", headers=trainer, json={**aud, "exclude": [i]}).json()
    assert r["count"] == 1 and r["excluded"] == 1
    foreign = group(client, admin)
    for h_aud in ({"mode": "custom", "groups": [foreign["id"]]}, {"mode": "custom"}):
        assert client.post("/api/assessment-audience/preview", headers=trainer, json=h_aud).status_code == 422

    aid = make(client, trainer, [e], publish=False)
    assert client.patch(f"/api/assessments/{aid}/audience", headers=trainer, json={**aud, "exclude": [i]}).status_code == 200
    assert client.post(f"/api/assessments/{aid}/publish", headers=trainer).status_code == 200
    m = client.get(f"/api/assessments/{aid}/monitor", headers=trainer).json()
    assert m["totals"]["assigned"] == 1 and sorted(m["people"][0]["via"])[-1] == "Selected" and len(m["people"][0]["via"]) == 3
    assert join(client, intern, aid).status_code == 403                  # excluded
    # changing the group afterwards does not change the running assessment
    client.post(f"/api/groups/{b['id']}/members", headers=trainer, json={"user_ids": [i]})
    client.post(f"/api/groups/{a['id']}/members/remove", headers=trainer, json={"user_ids": [e]})
    assert join(client, intern, aid).status_code == 403 and join(client, employee, aid).status_code == 200
    # a deliberate change by the trainer does; nobody who started is removed
    r = client.patch(f"/api/assessments/{aid}/audience", headers=trainer, json={"mode": "custom", "people": [i]})
    assert r.status_code == 200
    assert join(client, intern, aid).status_code == 200 and beat(client, employee, aid).status_code == 200
    warn = client.post("/api/assessment-audience/preview", headers=trainer, json=aud).json()["conflicts"]
    assert {c["id"] for c in warn} == {e, i}


def test_empty_selection_cannot_be_published(client, trainer, employee):
    g = group(client, trainer)
    aid = make(client, trainer, [uid(client, employee)], publish=False)
    client.patch(f"/api/assessments/{aid}/audience", headers=trainer, json={"mode": "custom", "groups": [g["id"]]})
    r = client.post(f"/api/assessments/{aid}/publish", headers=trainer)
    assert r.status_code == 422 and "Nobody is selected" in r.text
    assert client.get(f"/api/assessments/{aid}", headers=trainer).json()["status"] == "draft"


def test_run_again_can_use_groups(client, trainer, employee):
    e = uid(client, employee)
    g = group(client, trainer)
    client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": [e]})
    aid = make(client, trainer, [e])
    r = client.post(f"/api/assessments/{aid}/run-again", headers=trainer,
                    json={"audience": {"mode": "custom", "groups": [g["id"]]}})
    assert r.status_code == 201 and r.json()["audience_summary"] == g["name"]
    assert join(client, employee, r.json()["id"]).status_code == 200


# --------------------------------------------------------------------------- reports
def test_reports_contain_the_new_columns(client, trainer, employee):
    e = uid(client, employee)
    g = group(client, trainer, "తెలుగు బ్యాచ్ " + uuid.uuid4().hex[:4])
    client.post(f"/api/groups/{g['id']}/members", headers=trainer, json={"user_ids": [e]})
    aid = make(client, trainer, [e], security=CAM, publish=False)
    client.patch(f"/api/assessments/{aid}/audience", headers=trainer, json={"mode": "custom", "groups": [g["id"]]})
    client.post(f"/api/assessments/{aid}/publish", headers=trainer)
    join(client, employee, aid, camera_consent=True)
    beat(client, employee, aid, [ev("multi_face", 500, 100, faces=2), ev("nav_blocked", 50, 0, path="/attendance")])
    x = person(client, trainer, aid, e)["events"][0]
    client.post(f"/api/assessments/{aid}/events/{x['id']}/review", headers=trainer, json={"review": "dismissed"})
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    text = client.get(f"/api/assessments/{aid}/report.csv", headers=trainer).content.decode("utf-8-sig")
    for want in (f"Group: {g['name']}", "Several faces", "Live AI proctoring", "Automatic face check", "False alarm",
                 "2 faces", "/attendance", "Blocked navigation"):
        assert want in text, want
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(client.get(f"/api/assessments/{aid}/report.xlsx", headers=trainer).content))
    head = [c.value for c in wb["Results"][1]]
    row = [c.value for c in wb["Results"][2]]
    assert row[head.index("Several faces")] == 1 and row[head.index("Blocked navigation")] == 1
    for url in (f"/api/assessments/{aid}/report.pdf", f"/api/assessments/{aid}/people/{e}/report.pdf"):
        r = client.get(url, headers=trainer)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"


# --------------------------------------------------------------------------- upgrade from 2.3.0
def test_upgrade_adds_everything_and_keeps_running_assessments(tmp_path):
    """Runs the real migration on a database that has the 2.3.0 columns only."""
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path
    db = tmp_path / "old.db"
    root = Path(__file__).resolve().parent.parent
    code = "from app.database import create_schema; create_schema()"
    env = {"DATABASE_URL": f"sqlite:///{db}", "APP_ENV": "test", "PATH": "/usr/bin:/bin", "MAIL_PROVIDER": "none",
           "JWT_SECRET": "x" * 40}
    subprocess.run([sys.executable, "-c", code], cwd=root, env=env, check=True, capture_output=True)
    c = sqlite3.connect(db)
    for t in ("assessment_participants", "group_members", "participant_groups"):
        c.execute(f"DROP TABLE {t}")
    new = {"assessments": ["participants_frozen_at"], "assessment_attempts": ["counters", "camera_consent_at", "camera_state",
           "camera_faces"], "proctor_events": ["tallied", "details", "review", "reviewed_at"]}
    for t, cols in new.items():
        for col in cols:
            c.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    c.execute("DELETE FROM app_settings") if c.execute("SELECT 1 FROM sqlite_master WHERE name='app_settings'").fetchone() else None
    c.execute("INSERT INTO users (id, username, full_name, role, password_hash, is_active, must_change_password, created_at)"
              " VALUES (1, 'kept', 'Kept Person', 'employee', 'x', 1, 0, '2026-01-01')")
    c.commit()
    c.close()
    subprocess.run([sys.executable, "-c", code], cwd=root, env=env, check=True, capture_output=True)
    c = sqlite3.connect(db)
    assert c.execute("SELECT full_name FROM users").fetchall() == [("Kept Person",)]
    for t, cols in new.items():
        have = {r[1] for r in c.execute(f"PRAGMA table_info({t})")}
        assert set(cols) <= have
    assert c.execute("SELECT count(*) FROM assessment_participants").fetchone() == (0,)


def test_unfrozen_assessment_still_resolves_live(client, trainer, employee):
    """Assessments published by 2.3.0 have no fixed list and must keep working after the upgrade."""
    from app.database import SessionLocal
    from app.models import Assessment, AssessmentParticipant
    e = uid(client, employee)
    aid = make(client, trainer, [e])
    with SessionLocal() as db:
        db.get(Assessment, aid).participants_frozen_at = None
        db.query(AssessmentParticipant).filter_by(assessment_id=aid).delete()
        db.commit()
    assert join(client, employee, aid).status_code == 200
    assert client.get(f"/api/assessments/{aid}/monitor", headers=trainer).json()["totals"]["assigned"] == 1


# --------------------------------------------------------------------------- privacy scanner and required full screen
def qr_of(client, trainer, aid, n=0, right=True):
    q = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"][n]
    return q, next(o for o in q["options"] if o["is_correct"] is right)


def ident(client, h, payload, aid=None):
    return client.post("/api/assessments/scan/identify", headers=h, json={"payload": payload, "assessment_id": aid}).json()


def test_privacy_scanner_never_sends_question_or_answer_texts(client, trainer, employee):
    aid = make(client, trainer, [uid(client, employee)], mode="qr", security=ADV, scanner="privacy")
    active = client.get("/api/exam/active", headers=employee).json()["items"]
    assert next(a for a in active if a["id"] == aid)["scanner"] == "privacy"
    assert join(client, employee, aid).json()["settings"]["scanner"] == "privacy"
    q, o = qr_of(client, trainer, aid)
    who = ident(client, employee, o["qr_url"], aid)
    assert who == {"type": "answer", "valid": True, "letter": o["letter"], "question": 1, "options": len(q["options"]),
                   "assessment_id": aid}
    pre = client.get("/api/assessments/scan/preview", headers=employee, params={"payload": o["qr_url"]})
    done = client.post("/api/assessments/scan", headers=employee, json={"qr_payload": o["qr_url"]})
    again = client.get("/api/assessments/scan/preview", headers=employee, params={"payload": o["qr_url"]})
    me = client.get(f"/api/assessments/{aid}/me", headers=employee)
    for r in (pre, done, again, me):
        assert r.status_code == 200, r.text
        assert "Question number" not in r.text and "right 0" not in r.text and "wrong" not in r.text
    assert done.json()["option"]["letter"] == o["letter"]
    # Identifying never answers anything, and the first answer stays.
    other = qr_of(client, trainer, aid, 1)[1]
    ident(client, employee, other["qr_url"], aid)
    assert client.get(f"/api/assessments/{aid}/me", headers=employee).json()["answered"] == 1
    assert client.post("/api/assessments/scan", headers=employee,
                       json={"qr_payload": qr_of(client, trainer, aid, 0, False)[1]["qr_url"]}).status_code == 409
    # The trainer sees everything, and the person too once it has ended.
    assert "Question number" in client.get(f"/api/assessments/{aid}", headers=trainer).text
    assert client.post(f"/api/assessments/{aid}/close", headers=trainer).status_code == 200
    assert "Question number" in client.get(f"/api/assessments/{aid}/me", headers=employee).text


def test_identify_accepts_only_codes_of_the_own_running_assessment(client, trainer, employee, intern):
    e = uid(client, employee)
    aid = make(client, trainer, [e], mode="qr", scanner="privacy")
    other = make(client, trainer, [uid(client, intern)], mode="qr")
    second = make(client, trainer, [e], mode="qr")
    mine, theirs, mine2 = (qr_of(client, trainer, x)[1]["qr_url"] for x in (aid, other, second))
    assert ident(client, employee, mine, aid)["valid"] and ident(client, employee, mine)["valid"]
    assert ident(client, employee, mine2, aid) == {"type": "answer", "valid": False}             # another assessment
    assert ident(client, employee, theirs) == {"type": "answer", "valid": False}                  # not assigned
    assert ident(client, employee, "https://example.com/x") == {"type": "other", "valid": False}
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    assert not ident(client, employee, mine, aid)["valid"]
    assert client.post("/api/assessments/scan/identify", headers=trainer, json={"payload": mine}).status_code == 403


def test_normal_scanner_and_old_settings_still_show_texts(client, trainer, employee):
    aid = make(client, trainer, [uid(client, employee)], mode="qr", security=ADV)
    assert join(client, employee, aid).json()["settings"]["scanner"] == "normal"
    _, o = qr_of(client, trainer, aid)
    p = client.get("/api/assessments/scan/preview", headers=employee, params={"payload": o["qr_url"]}).json()
    assert p["question"]["text"] and p["option"]["text"] and p["private"] is False


@pytest.mark.parametrize("n", [2, 10])
def test_two_to_ten_options(client, trainer, employee, n):
    body = {"title": "Options", "mode": "qr", "audience": {"mode": "people", "values": [uid(client, employee)]},
            "exam_settings": {"scanner": "privacy"},
            "questions": [{"text": "Many?", "options": [{"text": f"o{i}", "is_correct": i == 0} for i in range(n)]}]}
    aid = client.post("/api/assessments", headers=trainer, json=body).json()["id"]
    assert client.post(f"/api/assessments/{aid}/publish", headers=trainer).status_code == 200
    q = client.get(f"/api/assessments/{aid}", headers=trainer).json()["questions"][0]
    got = [ident(client, employee, o["qr_url"], aid) for o in q["options"]]
    assert [g["letter"] for g in got] == list("ABCDEFGHIJ")[:n] and {g["options"] for g in got} == {n}


def test_full_screen_is_required_from_advanced_and_counts_once(client, trainer, employee):
    e = uid(client, employee)
    basic = make(client, trainer, [e])
    assert join(client, employee, basic).json()["settings"]["fullscreen"] is False
    client.post(f"/api/assessments/{basic}/close", headers=trainer)
    for mode in ("mobile", "qr"):
        aid = make(client, trainer, [e], mode=mode, security=ADV, fullscreen=False)
        assert join(client, employee, aid).json()["settings"]["fullscreen"] is True
        first = beat(client, employee, aid, events=[away("fs-exit-1", 5000, 2000, "fullscreen_exit")]).json()
        assert first["attempt"]["switches"] == 1 and "full screen" in first["warnings"][0]["message"]
        # The same absence, also reported as a hidden page, is one violation.
        assert beat(client, employee, aid, events=[away("hidden-1", 4500, 1500, "page_hidden")]).json()["attempt"]["switches"] == 1
        # A browser without full screen is noted once and costs nothing.
        for u in ("nofull-1", "nofull-2"):
            r = beat(client, employee, aid, events=[away(u, 0, 0, "fullscreen_unavailable")]).json()
        assert r["attempt"]["switches"] == 1
        seen = client.get(f"/api/assessments/{aid}/monitor/{e}", headers=trainer).text
        assert seen.count('"fullscreen_unavailable"') == 1
        client.post(f"/api/assessments/{aid}/close", headers=trainer)


def test_full_screen_exits_end_the_attempt_at_the_limit(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], mode="qr", security=ADV)
    join(client, employee, aid)
    freeze("2026-12-12 09:05")
    for i, ago in enumerate((60000, 40000, 20000)):
        r = beat(client, employee, aid, events=[away(f"fs-exit-{i}", ago, 1000, "fullscreen_exit")])
    assert r.json()["attempt"]["status"] == "terminated"
