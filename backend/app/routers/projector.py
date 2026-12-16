"""The projector: an independent window that shows the assessment and nothing else.

Everything a projector can ever receive is built in presentation(). It holds no participant, number of answers, score,
warning or trainer note, no question that has not been released, and a correct answer only after the trainer released it
for the big screen. The trainer's floating preview uses the same function, so both always show the same.
"""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import SessionLocal, get_db
from ..models import Assessment, Question, User
from ..security import require_staff_trainer
from ..services import exam_settings as xs
from ..services import projector as svc
from ..services.realtime import Conn, after_commit, commit, hub
from ..utils import audit, iso_ms, now_utc
from . import assessments as ar
from .exam import AUTH_TIMEOUT_S, RECHECK_S, _origin_ok

router = APIRouter(tags=["Projector"])
_key = HTTPBearer(auto_error=False)
MAX_WINDOWS = 10                  # live connections per assessment; further windows still work by asking regularly


# --------------------------------------------------------------------------- what the big screen shows
def _released(a: Assessment, q: Question, at) -> bool:
    """May this question be on the big screen now? Never before it was opened (self-paced: while the assessment is open)."""
    if a.delivery not in ar.TIMED_MODES:
        return ar.state_of(a, at) == "active"
    return ar.question_phase(q, at) in ("running", "ended")


def _on_stage(a: Assessment, at) -> Question | None:
    """Running or being scanned, else the trainer's choice, else the last one that ended."""
    if not a.questions or ar.state_of(a, at) != "active":
        return None
    if a.delivery in ar.TIMED_MODES:
        if (q := ar._running_question(a, at) or ar._scanning_question(a, at)) is not None:
            return q
    chosen = ar.projector_view(a)["question"]
    if (q := next((q for q in a.questions if q.id == chosen and _released(a, q, at)), None)) is not None:
        return q
    if a.delivery not in ar.TIMED_MODES:
        return a.questions[0]
    return max((q for q in a.questions if ar.question_phase(q, at) == "ended"), key=lambda q: (q.closes_at, q.position),
               default=None)


def presentation(a: Assessment, request: Request | None, at=None) -> dict:
    at = at or now_utc()
    state, timed, single = ar.state_of(a, at), a.delivery in ar.TIMED_MODES, xs.single(a)
    out = {"server_now": iso_ms(at), "title": a.title, "state": state, "total": len(a.questions),
           "format": "single" if single else "multiple", "presentation": xs.of(a)["presentation"], "untimed": xs.untimed(a),
           "opens_at": None, "question": None}
    q = _on_stage(a, at)                             # None once the assessment has ended: only its title is left
    if q is None:
        start = ar.timed_start(a) if a.delivery == "timed" else a.starts_at
        out["opens_at"] = iso_ms(start) if start and start > at else None
        return out
    phase = ar.question_phase(q, at) if timed else "open"
    item = {"number": q.position + 1, "phase": phase, "duration_s": q.time_limit_s if timed else None,
            "closes_at": iso_ms(q.closes_at) if phase == "running" else None, "text": None, "options": [],
            "code": None, "answer_shown": False}
    out["question"] = item
    accepting = phase in ("scanning", "running", "open")
    if accepting and (code := ar.question_code(a, q, request, at)):
        item["code"] = code["image"]
    if phase == "scanning":                          # only the number and the code: the question is not released yet
        return out
    shown = phase == "ended" and q.id in ar.projector_view(a)["answers"]
    if xs.board_question(a):
        # The answers are on the phones, in another order on every phone, so a letter means nothing here. Released, the
        # correct answer is shown by its text alone.
        item.update(text=q.text, answer_shown=shown, options=[
            {"letter": None, "text": o.text, "image": None, "is_correct": True} for o in q.options if shown and o.is_correct])
        return out
    item.update(text=q.text, answer_shown=shown, options=[
        {"letter": o.letter, "text": o.text, "image": ar.option_code(a, o, request)["qr_image"],
         **({"is_correct": o.is_correct} if shown else {})} for o in q.options])
    return out


# --------------------------------------------------------------------------- trainer
def _presentable(db: Session, aid: int, user: User) -> Assessment:
    a = ar._managed(db, aid, user)
    if a.mode == "mobile":
        raise HTTPException(409, "The questions of a mobile exam are on the phones; there is nothing for a projector.")
    if a.status == "draft":
        raise HTTPException(409, "Publish the assessment first.")
    ar._sync(db, a)
    return a


@router.get("/api/assessments/{aid}/projector", summary="What the projector shows now (for the floating preview)")
def preview(aid: int, request: Request, user: User = Depends(require_staff_trainer), db: Session = Depends(get_db)):
    return presentation(_presentable(db, aid, user), request)


@router.post("/api/assessments/{aid}/projector", status_code=201, summary="Key for a read-only projector window")
def open_projector(aid: int, request: Request, user: User = Depends(require_staff_trainer),
                   db: Session = Depends(get_db)):
    a = _presentable(db, aid, user)
    if ar.state_of(a) == "ended":
        raise HTTPException(409, "This assessment has ended.")
    audit(db, user, "assessment.projector_opened", f"Opened the projector view of “{a.title}”", entity_type="assessment",
          entity_id=a.id, request=request)
    commit(db)
    return {"key": svc.new_key(user, a), "expires_in_s": svc.HOURS * 3600}


class ShowIn(BaseModel):
    question_id: int
    show: bool = True                  # put this question on the projector (False: follow the running question again)
    answer: bool | None = None         # also release (True) or hide (False) its correct answer there


@router.post("/api/assessments/{aid}/projector/show", summary="Choose a released question, or release its answer there")
def show(aid: int, body: ShowIn, request: Request, user: User = Depends(require_staff_trainer),
         db: Session = Depends(get_db)):
    a = _presentable(db, aid, user)
    at = now_utc()
    q = ar._question(a, body.question_id)
    if ar.state_of(a, at) == "ended":
        raise HTTPException(409, "This assessment has ended.")
    if not _released(a, q, at):
        raise HTTPException(409, {"reason": "not_released", "message": f"Question {q.position + 1} has not been released "
                                  "yet, so it cannot be shown on the projector."})
    if body.answer and not (a.delivery in ar.TIMED_MODES and ar.question_phase(q, at) == "ended"):
        raise HTTPException(409, {"reason": "still_open", "message": "The correct answer can be shown when the question "
                                  "is closed."})
    v = ar.projector_view(a)
    answers = v["answers"] if body.answer is None else [i for i in v["answers"] if i != q.id] + [q.id] * body.answer
    a.projector_view = {"question": q.id if body.show else None, "answers": answers}
    if body.answer is not None:
        audit(db, user, "assessment.projector_answer", f"{'Showed' if body.answer else 'Hid'} the answer of Q{q.position + 1} "
              f"of “{a.title}” on the projector", entity_type="assessment", entity_id=a.id, request=request)
    after_commit(db, lambda: hub.stage_changed(aid))
    commit(db)
    return ar.live_out(db, a, request, at)


# --------------------------------------------------------------------------- projector window
@router.get("/api/projector", summary="The presentation, for a projector window (its own key, no sign-in)")
def projector_state(request: Request, response: Response, creds: HTTPAuthorizationCredentials | None = Depends(_key),
                    db: Session = Depends(get_db)):
    a, sid = svc.open_key(db, creds.credentials if creds else "")
    response.headers["Cache-Control"] = "no-store"
    ar._sync(db, a)
    hub.projector_seen(a.id, sid)
    return presentation(a, request)


@router.websocket("/api/projector/ws")
async def projector_socket(ws: WebSocket):
    """Pushes {"type": "stage"} when there is something new to ask for, and nothing else. First message:
    {"type": "auth", "key": ...}. Afterwards only "ping" is answered; a projector cannot ask for or change anything."""
    if not _origin_ok(ws):
        await ws.close(code=4403)
        return
    await ws.accept()

    def check(key: str) -> tuple[int, str]:
        with SessionLocal() as db:
            a, sid = svc.open_key(db, key)
            return a.id, sid

    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT_S))
        key = str(first.get("key") or "") if isinstance(first, dict) and first.get("type") == "auth" else ""
        aid, sid = await asyncio.to_thread(check, key)
    except WebSocketDisconnect:
        return
    except (HTTPException, ValueError, asyncio.TimeoutError):
        await ws.close(code=4401)
        return
    if len(hub.projectors[aid]) >= MAX_WINDOWS:
        await ws.close(code=4429)
        return
    conn = Conn(0, "projector", asyncio.get_running_loop())
    hub.projectors[aid].add(conn)

    async def sender():
        while True:
            await ws.send_json(await conn.queue.get())

    async def rechecker():
        while True:
            await asyncio.sleep(RECHECK_S)
            try:
                await asyncio.to_thread(check, key)
            except HTTPException:
                await ws.close(code=4401)
                return

    async def receiver():
        seen, since = 0, time.monotonic()
        while True:
            text = await ws.receive_text()
            if time.monotonic() - since > 10:
                seen, since = 0, time.monotonic()
            seen += 1
            if seen > 30 or len(text) > 200:
                await ws.close(code=4429)
                return
            if text == '{"type":"ping"}':
                conn.push({"type": "pong"})

    tasks: list[asyncio.Task] = []
    try:
        await ws.send_json({"type": "hello"})
        tasks = [asyncio.create_task(x()) for x in (sender, rechecker, receiver)]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.projectors[aid].discard(conn)
        if not hub.projectors[aid]:
            hub.projectors.pop(aid, None)
        hub.projector_gone(aid, sid)
        for t in tasks:
            t.add_done_callback(lambda x: x.cancelled() or x.exception())
            t.cancel()
