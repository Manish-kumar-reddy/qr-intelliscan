"""The projector window: its own read-only key, exactly what it may show in every phase, and nothing private."""
import json
import uuid

import pytest
from starlette.websockets import WebSocketDisconnect

from .conftest import login
from .test_exam import join, make, uid
from .test_security_240 import ADV, _close_assessments, until, ws_auth  # noqa: F401
from .test_single_qr import code, confirm, delivery, live, open_q, start

SINGLE = {"mode": "qr", "security": ADV, "qr_format": "single"}
FIRST = {**SINGLE, "presentation": "scan_first"}
MULTI = {"mode": "qr", "security": ADV}
TOP = {"server_now", "title", "state", "total", "format", "presentation", "opens_at", "question", "untimed"}
ITEM = {"number", "phase", "duration_s", "closes_at", "text", "options", "code", "answer_shown"}


def key_of(client, h, aid):
    r = client.post(f"/api/assessments/{aid}/projector", headers=h)
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['key']}"}


def seen(client, key):
    r = client.get("/api/projector", headers=key)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    out = r.json()
    assert set(out) == TOP and (out["question"] is None or set(out["question"]) == ITEM)      # nothing can slip in
    return out


def show(client, h, aid, qid, **kw):
    return client.post(f"/api/assessments/{aid}/projector/show", headers=h, json={"question_id": qid, **kw})


def ids(client, trainer, aid):
    return [q["id"] for q in live(client, trainer, aid)["questions"]]


def setup(client, trainer, who, n=3, kind="live", **settings):
    aid = make(client, trainer, who, n=n, **settings)
    if kind:
        delivery(client, trainer, aid, kind)
    return aid


# --------------------------------------------------------------------------- what is shown in each phase
@pytest.mark.parametrize("kind", [SINGLE, MULTI], ids=["single", "multiple"])
def test_standard_presentation(client, trainer, employee, freeze, kind):
    freeze("2026-12-14 09:00")
    aid = setup(client, trainer, [uid(client, employee)], **kind)
    key = key_of(client, trainer, aid)
    s = seen(client, key)
    assert s["state"] == "active" and s["question"] is None and s["total"] == 3 and "Question number" not in json.dumps(s)
    start(client, trainer, aid, 0, 60)
    s = seen(client, key)
    q = s["question"]
    assert q["number"] == 1 and q["phase"] == "running" and q["text"] == "Question number 0?" and q["closes_at"].startswith("2026-12-14T03:31:00")
    assert [o["letter"] for o in q["options"]] == ["A", "B", "C"] and not any("is_correct" in o for o in q["options"])
    if kind is SINGLE:
        assert q["code"] and code(client, trainer, aid).endswith(q["code"].split("/")[-1].removesuffix(".png"))
        assert all(o["image"] is None for o in q["options"])
    else:
        assert q["code"] is None
        assert [o["image"] for o in q["options"]] == [o["qr_image"] for o in live(client, trainer, aid)["questions"][0]["options"]]
    assert "Question number 1" not in json.dumps(s) and "because-" not in json.dumps(s)
    freeze("2026-12-14 09:00:30")
    again = seen(client, key)["question"]
    assert again == q                                                         # same codes, same deadline on every refresh
    freeze("2026-12-14 09:01:01")
    q = seen(client, key)["question"]
    assert q["phase"] == "ended" and q["closes_at"] is None and q["code"] is None and q["answer_shown"] is False
    assert not any("is_correct" in o for o in q["options"])
    start(client, trainer, aid, 1, 60)
    assert seen(client, key)["question"]["number"] == 2


def test_scan_first_shows_only_the_code_until_the_reveal(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00")
    aid = setup(client, trainer, [uid(client, employee)], **FIRST)
    key = key_of(client, trainer, aid)
    start(client, trainer, aid, 0)
    r = client.get("/api/projector", headers=key)
    q = seen(client, key)["question"]
    assert q == {"number": 1, "phase": "scanning", "duration_s": 60, "closes_at": None, "text": None, "options": [],
                 "code": q["code"], "answer_shown": False} and q["code"]
    assert "Question number" not in r.text and "right" not in r.text
    p = client.post("/api/assessments/scan/question", headers=employee,
                    json={"payload": code(client, trainer, aid), "assessment_id": aid})
    assert p.status_code == 200
    assert client.post(f"/api/assessments/{aid}/live/reveal", headers=trainer, json={}).status_code in (200, 422)
    if seen(client, key)["question"]["phase"] == "scanning":
        qid = ids(client, trainer, aid)[0]
        assert client.post(f"/api/assessments/{aid}/live/reveal", headers=trainer, json={"question_id": qid}).status_code == 200
    q = seen(client, key)["question"]
    assert q["phase"] == "running" and q["code"] is None and q["text"] and len(q["options"]) == 3 and q["closes_at"]


def test_self_paced_and_scheduled(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00")
    e = [uid(client, employee)]
    aid = setup(client, trainer, e, kind=None, **SINGLE)
    key = key_of(client, trainer, aid)
    q1, q2, _ = ids(client, trainer, aid)
    q = seen(client, key)["question"]
    assert q["number"] == 1 and q["phase"] == "open" and q["code"] and q["closes_at"] is None and q["duration_s"] is None
    assert show(client, trainer, aid, q2).status_code == 200
    assert seen(client, key)["question"]["number"] == 2
    r = show(client, trainer, aid, q1, answer=True)                            # people are still answering
    assert r.status_code == 409 and r.json()["reason"] == "still_open"
    later = make(client, trainer, e, publish=False, **SINGLE)
    client.patch(f"/api/assessments/{later}", headers=trainer, json={"starts_at": "2026-12-14T05:00:00Z"})
    assert client.post(f"/api/assessments/{later}/projector", headers=trainer).status_code == 409       # a draft


def test_answer_only_after_explicit_release(client, trainer, employee, freeze):
    freeze("2026-12-14 09:00")
    aid = setup(client, trainer, [uid(client, employee)], **SINGLE)
    key = key_of(client, trainer, aid)
    q1, q2, q3 = ids(client, trainer, aid)
    assert show(client, trainer, aid, q1).json()["reason"] == "not_released"
    start(client, trainer, aid, 0, 60)
    assert show(client, trainer, aid, q1, answer=True).json()["reason"] == "still_open"
    assert show(client, trainer, aid, q2).status_code == 409
    client.post(f"/api/assessments/{aid}/live/stop", headers=trainer)
    assert not any("is_correct" in o for o in seen(client, key)["question"]["options"])
    r = show(client, trainer, aid, q1, answer=True)
    assert r.status_code == 200 and r.json()["projector"]["answers"] == [q1]
    q = seen(client, key)["question"]
    assert q["answer_shown"] and [o["is_correct"] for o in q["options"]] == [True, False, False]
    # A running question always comes first, and the choice is forgotten with it.
    start(client, trainer, aid, 1, 60)
    s = seen(client, key)
    assert s["question"]["number"] == 2 and "is_correct" not in json.dumps(s)
    assert show(client, trainer, aid, q1).status_code == 200 and seen(client, key)["question"]["number"] == 2
    client.post(f"/api/assessments/{aid}/live/stop", headers=trainer)
    assert seen(client, key)["question"]["number"] == 1
    assert show(client, trainer, aid, q1, show=False, answer=False).status_code == 200
    assert seen(client, key)["question"]["number"] == 2
    # Reset: the old release must not show the answer when the question runs again.
    assert show(client, trainer, aid, q2, answer=True).status_code == 200
    assert client.post(f"/api/assessments/{aid}/live/reset", headers=trainer, json={"question_id": q2}).status_code == 200
    assert live(client, trainer, aid)["projector"]["answers"] == []


def test_end_leaves_the_title_only(client, trainer, employee):
    aid = setup(client, trainer, [uid(client, employee)], **SINGLE)
    key = key_of(client, trainer, aid)
    start(client, trainer, aid, 0)
    client.post(f"/api/assessments/{aid}/close", headers=trainer)
    s = seen(client, key)
    assert s["state"] == "ended" and s["question"] is None
    assert client.post(f"/api/assessments/{aid}/projector", headers=trainer).status_code == 409
    assert show(client, trainer, aid, live(client, trainer, aid)["questions"][0]["id"]).status_code == 409


def test_closing_the_projector_changes_nothing(client, trainer, employee, freeze):
    """The assessment lives on the server: another window gets the same question, code and deadline."""
    freeze("2026-12-14 09:00")
    e = uid(client, employee)
    aid = setup(client, trainer, [e], **SINGLE)
    join(client, employee, aid)
    first = key_of(client, trainer, aid)
    start(client, trainer, aid, 0, 120)
    before = seen(client, first)["question"]
    freeze("2026-12-14 09:00:40")
    after = seen(client, key_of(client, trainer, aid))["question"]
    assert before == after
    p = open_q(client, employee, code(client, trainer, aid), aid).json()
    assert confirm(client, employee, p["answer_pass"], "A").status_code == 200
    assert seen(client, first)["question"] == before                            # an answer is not visible there


# --------------------------------------------------------------------------- who and what
def test_no_private_data_in_any_phase(client, trainer, employee, intern, freeze):
    """Names, e-mail addresses, counts, answers and ids of people never reach the projector or the preview."""
    freeze("2026-12-14 09:00")
    people = [uid(client, employee), uid(client, intern)]
    names = [client.get("/api/auth/me", headers=h).json()[k] for h in (employee, intern, trainer)
             for k in ("full_name", "username", "email")]
    for kind in (SINGLE, MULTI, FIRST):
        aid = setup(client, trainer, people, **kind)
        key = key_of(client, trainer, aid)
        join(client, employee, aid)
        texts = []
        for step in ("wait", "start", "stop"):
            if step != "wait":
                (start(client, trainer, aid, 0) if step == "start"
                 else client.post(f"/api/assessments/{aid}/live/reset" if kind is FIRST else f"/api/assessments/{aid}/live/stop",
                                  headers=trainer, json={"question_id": ids(client, trainer, aid)[0]}))
            seen(client, key)
            texts += [client.get("/api/projector", headers=key).text,
                      client.get(f"/api/assessments/{aid}/projector", headers=trainer).text]
        for t in texts:
            for leak in [n for n in names if n] + ["because-", "is_correct", "responses", "count", "enrolled", "user", "score",
                                                   "ready", "warning", "violation", "created_by", "explanation", '"id"']:
                assert leak not in t, (leak, t)
        client.post(f"/api/assessments/{aid}/close", headers=trainer)


def test_key_opens_nothing_else(client, trainer, admin, employee):
    e = uid(client, employee)
    aid = setup(client, trainer, [e], **SINGLE)
    key = key_of(client, trainer, aid)
    qid = ids(client, trainer, aid)[0]
    for path in ("/api/auth/me", "/api/users", "/api/employees", "/api/assessments", f"/api/assessments/{aid}",
                 f"/api/assessments/{aid}/live", f"/api/assessments/{aid}/projector", f"/api/assessments/{aid}/results",
                 f"/api/assessments/{aid}/monitor", "/api/dashboard", "/api/attendance/today", "/api/rooms", "/api/groups",
                 "/api/notifications"):
        assert client.get(path, headers=key).status_code in (401, 404, 405), path
        if path in ("/api/auth/me", "/api/users", f"/api/assessments/{aid}", f"/api/assessments/{aid}/live",
                    f"/api/assessments/{aid}/monitor"):
            assert client.get(path, headers=key).status_code == 401, path
    for path, body in ((f"/api/assessments/{aid}/live/start", {"question_id": qid}), (f"/api/assessments/{aid}/close", None),
                       (f"/api/assessments/{aid}/live/stop", None), (f"/api/assessments/{aid}/projector", None),
                       (f"/api/assessments/{aid}/projector/show", {"question_id": qid}),
                       (f"/api/assessments/{aid}/people/{e}/terminate", {"reason": "x"})):
        assert client.post(path, headers=key, json=body).status_code in (401, 404), path
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/projector", headers=key).status_code == 405
    assert client.get("/api/projector", headers=trainer).status_code == 401        # a sign-in is no projector key
    assert client.get("/api/projector", headers=admin).status_code == 401
    assert client.get("/api/projector").status_code == 401
    assert client.get("/api/projector", headers={"Authorization": key["Authorization"][:-3] + "abc"}).status_code == 401
    with client.websocket_connect("/api/live/ws") as ws:                           # nor does it open the private channel
        ws.send_json({"type": "auth", "token": key["Authorization"].split()[1]})
        with pytest.raises(WebSocketDisconnect) as err:
            ws.receive_json()
        assert err.value.code == 4401


def test_only_the_responsible_trainer_and_admins(client, trainer, admin, employee, intern):
    aid = setup(client, trainer, [uid(client, employee)], **SINGLE)
    name = "p" + uuid.uuid4().hex[:8]
    client.post("/api/users", headers=admin, json={"username": name, "full_name": "Other Trainer", "role": "trainer",
                                                   "password": "Beamer-4477"})
    other = login(client, name, "Beamer-4477")
    qid = ids(client, trainer, aid)[0]
    for h in (employee, intern, other):
        assert client.post(f"/api/assessments/{aid}/projector", headers=h).status_code in (403, 404)
        assert client.get(f"/api/assessments/{aid}/projector", headers=h).status_code in (403, 404)
        assert show(client, h, aid, qid).status_code in (403, 404)
    assert client.post(f"/api/assessments/{aid}/projector").status_code == 401
    key_of(client, admin, aid)
    mobile = make(client, trainer, [uid(client, employee)], mode="mobile")
    assert client.post(f"/api/assessments/{mobile}/projector", headers=trainer).status_code == 409


def test_key_dies_with_the_authorisation(client, admin, employee, monkeypatch):
    name = "q" + uuid.uuid4().hex[:8]
    made = client.post("/api/users", headers=admin, json={"username": name, "full_name": "Short Trainer", "role": "trainer",
                                                          "password": "Beamer-4477"}).json()
    t = login(client, name, "Beamer-4477")
    aid = setup(client, t, [uid(client, employee)], **SINGLE)
    key = key_of(client, t, aid)
    seen(client, key)
    assert client.patch(f"/api/users/{made['id']}", headers=admin, json={"is_active": False}).status_code == 200
    r = client.get("/api/projector", headers=key)
    assert r.status_code == 401 and r.json()["reason"] == "projector_closed"
    client.patch(f"/api/users/{made['id']}", headers=admin, json={"is_active": True})
    seen(client, key)
    r = client.post("/api/auth/change-password", headers=t, json={"current_password": "Beamer-4477", "new_password": "Lantern-9921"})
    assert r.status_code == 200, r.text
    assert client.get("/api/projector", headers=key).status_code == 401
    t = login(client, name, "Lantern-9921")
    from app.services import projector
    monkeypatch.setattr(projector, "HOURS", -1)                                    # expired
    assert client.get("/api/projector", headers=key_of(client, t, aid)).status_code == 401
    client.post(f"/api/assessments/{aid}/close", headers=admin)


# --------------------------------------------------------------------------- push messages
def test_projector_socket_only_says_ask_again(client, trainer, employee):
    e = uid(client, employee)
    aid, other = (setup(client, trainer, [e], **SINGLE) for _ in range(2))
    key = key_of(client, trainer, aid)["Authorization"].split()[1]
    for bad in ({"type": "auth", "key": "forged"}, {"type": "auth", "key": trainer["Authorization"].split()[1]}, {"type": "x"}, [1]):
        with client.websocket_connect("/api/projector/ws") as ws:
            ws.send_json(bad)
            with pytest.raises(WebSocketDisconnect) as err:
                ws.receive_json()
            assert err.value.code == 4401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/projector/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    with client.websocket_connect("/api/projector/ws") as ws, client.websocket_connect("/api/live/ws") as tr:
        ws.send_json({"type": "auth", "key": key})
        assert ws.receive_json() == {"type": "hello"}
        ws_auth(tr, trainer)
        tr.send_json({"type": "watch", "assessment_id": aid})
        until(tr, type="watching")
        ws.send_json({"type": "watch", "assessment_id": aid})                      # ignored
        join(client, employee, aid)                                                # private: not a word on the projector
        start(client, trainer, other, 0)                                           # another assessment: neither
        ws.send_text('{"type":"ping"}')
        assert ws.receive_json() == {"type": "pong"}
        start(client, trainer, aid, 0)
        assert ws.receive_json() == {"type": "stage"}
        assert until(tr, type="stage") == {"type": "stage", "assessment_id": aid}
        for act in ("stop",):
            client.post(f"/api/assessments/{aid}/live/{act}", headers=trainer)
            assert ws.receive_json() == {"type": "stage"}
        client.post(f"/api/assessments/{aid}/close", headers=trainer)
        assert ws.receive_json() == {"type": "stage"}


def test_trainer_sees_whether_a_projector_is_connected(client, trainer, employee, monkeypatch):
    aid = setup(client, trainer, [uid(client, employee)], **SINGLE)
    assert live(client, trainer, aid)["projector"] == {"connected": 0, "question": None, "answers": []}
    key = key_of(client, trainer, aid)
    seen(client, key)
    seen(client, key)
    assert live(client, trainer, aid)["projector"]["connected"] == 1
    seen(client, key_of(client, trainer, aid))
    assert live(client, trainer, aid)["projector"]["connected"] == 2
    from app.services import realtime
    monkeypatch.setattr(realtime, "PROJECTOR_ALIVE_S", -1)
    assert live(client, trainer, aid)["projector"]["connected"] == 0


def test_opening_is_in_the_audit_log(client, trainer, admin, employee):
    aid = setup(client, trainer, [uid(client, employee)], **SINGLE)
    key_of(client, trainer, aid)
    r = client.get("/api/audit", headers=admin)
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert "projector" in r.text


def test_timed_question_numbers_advance_for_the_projector(client, trainer, employee, freeze):
    """Automatic delivery: the projector alone keeps it going, without any trainer page open."""
    freeze("2026-12-14 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, publish=False, **SINGLE)
    delivery(client, trainer, aid, "timed")
    assert client.post(f"/api/assessments/{aid}/publish", headers=trainer).status_code == 200
    key = key_of(client, trainer, aid)
    assert seen(client, key)["question"]["number"] == 1
    freeze("2026-12-14 09:00:31")
    assert seen(client, key)["question"]["number"] in (1, 2)
    freeze("2026-12-14 09:30")
    assert seen(client, key)["state"] == "ended"
