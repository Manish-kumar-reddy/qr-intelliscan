"""Release 2.4.4: a flood of requests from one phone stopped the whole server, so "Reveal Question" got no answer."""
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app import database
from app.database import RequestGate, ServerBusy, SessionLocal
from app.models import ActivityLog

from .test_exam import join, make, uid
from .test_security_240 import _close_assessments  # noqa: F401
from .test_security_242 import FIRST, reveal
from .test_single_qr import code, confirm, live, open_q, start, status

ORIGIN = {"Origin": "https://intelliscan.test"}


def again(client, trainer, aid, n):
    q = live(client, trainer, aid)["questions"][n]
    return client.post(f"/api/assessments/{aid}/live/start", json={"question_id": q["id"], "seconds": 99, "repeat": True}, headers=trainer)


def count(event, aid):
    with SessionLocal() as db:
        return db.scalar(select(func.count(ActivityLog.id)).where(ActivityLog.action == event, ActivityLog.entity_id == str(aid)))


@pytest.mark.parametrize("camera", [True, False])
def test_every_question_can_be_revealed_without_a_projector(client, trainer, employee, freeze, camera):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=4, **FIRST, front_camera=camera)
    assert join(client, employee, aid, camera_consent=camera).status_code == 200
    for n in range(4):
        freeze(f"2026-12-12 09:1{n}")
        start(client, trainer, aid, n, 30)
        assert open_q(client, employee, code(client, trainer, aid, n), aid).json()["ready"]
        d = reveal(client, trainer, aid, n).json()
        assert d["projector"]["connected"] == 0 and d["questions"][n]["phase"] == "running" and d["questions"][n]["remaining_ms"] == 30000
        a = status(client, employee, aid)["answer"]
        assert a["number"] == n + 1 and len(a["letters"]) == 3
        if n % 2:                                                   # the others let the time run out
            assert confirm(client, employee, a["answer_pass"]).status_code == 200


def test_repeating_start_and_reveal_changes_nothing(client, trainer, employee, freeze):
    freeze("2026-12-12 09:00")
    aid = make(client, trainer, [uid(client, employee)], n=2, **FIRST)
    start(client, trainer, aid, 0, 30)
    join(client, employee, aid)
    url = code(client, trainer, aid, 0)
    open_q(client, employee, url, aid)
    freeze("2026-12-12 09:01")
    r = again(client, trainer, aid, 0)                              # the answer to the first "Open scanning" was lost
    q = r.json()["questions"][0]
    assert r.status_code == 200 and q["code"]["url"] == url and q["ready"] == 1 and q["duration_s"] == 30
    first = reveal(client, trainer, aid, 0).json()["questions"][0]
    freeze("2026-12-12 09:01:20")
    r = reveal(client, trainer, aid, 0)
    q = r.json()["questions"][0]
    assert r.status_code == 200 and q["closes_at"] == first["closes_at"] and q["remaining_ms"] == 10000
    assert again(client, trainer, aid, 0).json()["questions"][0]["closes_at"] == first["closes_at"]
    assert count("assessment.question_revealed", aid) == 1 and count("assessment.question_started", aid) == 1
    assert status(client, employee, aid)["answer"]["letters"]        # nobody lost the scan
    freeze("2026-12-12 09:02")                                       # the time is over: it cannot be started again by a repeat
    assert reveal(client, trainer, aid, 0).status_code == 409 and again(client, trainer, aid, 0).status_code == 409


def test_a_flood_does_not_stop_the_server(client, trainer, employee, intern):
    """One phone with 150 requests at once, and the trainer reveals in the middle of it."""
    aid = make(client, trainer, [uid(client, employee), uid(client, intern)], n=2, **FIRST)
    start(client, trainer, aid, 0, 60)
    join(client, employee, aid)
    open_q(client, employee, code(client, trainer, aid, 0), aid)
    qid = live(client, trainer, aid)["questions"][0]["id"]
    with ThreadPoolExecutor(160) as pool:
        flood = [pool.submit(client.get, f"/api/assessments/scan/status?assessment_id={aid}", headers=employee) for _ in range(150)]
        t = time.monotonic()
        r = client.post(f"/api/assessments/{aid}/live/reveal", json={"question_id": qid}, headers=trainer)
        took = time.monotonic() - t
        codes = {f.result().status_code for f in flood}
    assert r.status_code == 200 and r.json()["questions"][0]["phase"] == "running" and codes <= {200, 503}
    assert took < 8, f"the trainer waited {took:.1f} s"
    assert status(client, employee, aid)["answer"]["letters"]


def test_busy_and_failed_answers_are_readable_by_the_website(client, trainer, monkeypatch):
    class Full(RequestGate):
        WAIT_S, PER_CLIENT, TOTAL = 0.05, 0, 0
    with monkeypatch.context() as m:
        m.setattr(database, "gate", Full())
        r = client.get("/api/assessments", headers={**trainer, **ORIGIN})
    assert r.status_code == 503 and r.json()["reason"] == "busy" and r.headers["retry-after"] == "2"
    assert r.headers["access-control-allow-origin"] == ORIGIN["Origin"]

    def broken(*_, **__):
        raise RuntimeError("made up for this test")
    with monkeypatch.context() as m:
        m.setattr("app.database.SessionLocal", broken)
        r = client.get("/api/assessments", headers={**trainer, **ORIGIN})
    assert r.status_code == 500 and "made up" not in r.text
    assert r.headers["access-control-allow-origin"] == ORIGIN["Origin"] and r.headers["x-request-id"]
    r = client.options("/api/assessments", headers={**ORIGIN, "Access-Control-Request-Method": "POST",
                                                    "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == ORIGIN["Origin"]
    assert "access-control-allow-origin" not in client.get("/api/health", headers={"Origin": "https://somewhere.test"}).headers


def test_gate_gives_places_back():
    class Small(RequestGate):
        TOTAL, PER_CLIENT, WAIT_S = 3, 2, 0.1

    async def run():
        g = Small()
        async with g.place("a"), g.place("a"):
            with pytest.raises(ServerBusy):                          # this client has its share
                async with g.place("a"):
                    pass
            async with g.place("b"):                                 # the others still get in
                with pytest.raises(ServerBusy):
                    async with g.place("c"):
                        pass

        async def hold():
            async with g.place("a"):
                await asyncio.sleep(9)
        tasks = [asyncio.create_task(hold()) for _ in range(5)]
        await asyncio.sleep(0.02)
        for t in tasks:
            t.cancel()                                               # the browser hung up while working or waiting
        await asyncio.gather(*tasks, return_exceptions=True)
        async with g.place("a"), g.place("a"), g.place("b"):
            pass
        total, clients = g._loops[asyncio.get_running_loop()]
        assert total._value == 3 and clients == {}
    asyncio.run(run())
