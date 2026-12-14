"""Signed codes for the format "one QR code per question".

A question has exactly one code from the moment it starts until it ends. The code names the question and the stored
server time of its start, signed with the server's secret. Nothing else goes into it, so polling, a page refresh, a
changed timer or new answers cannot alter it, and starting the question again always gives a different one.

When the question ends, that code is dead. For a rescan the trainer allowed afterwards, the question sheet shows a second
code (closed=True). It is useful only to a person with such a permission.

A code proves only that somebody saw the screen while the question was open. Person, assignment, question and deadline
are checked separately, when it is scanned and again when the answer is confirmed.

After a successful scan the phone gets a "pass": the same kind of signature, bound to this person and this run of the
question. Only with it can an answer be confirmed.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import struct
from datetime import datetime, timedelta, timezone

from ..config import get_settings

SELF_PACED_PASS_S = 30 * 60      # without a question timer
_EPOCH = datetime(1970, 1, 1)


def _sign(purpose: str, body: bytes) -> bytes:
    return hmac.new(get_settings().jwt_secret.encode(), purpose.encode() + b"|" + body, hashlib.sha256).digest()[:12]


def _seal(purpose: str, body: bytes) -> str:
    return base64.urlsafe_b64encode(body + _sign(purpose, body)).decode().rstrip("=")


def _open(purpose: str, token: str, size: int) -> bytes | None:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except (ValueError, TypeError):
        return None
    body, mac = raw[:size], raw[size:]
    return body if len(raw) == size + 12 and hmac.compare_digest(mac, _sign(purpose, body)) else None


def _epoch(at: datetime) -> int:
    return int(at.replace(tzinfo=timezone.utc).timestamp())


def _run(started: datetime) -> int:
    """Microseconds, as stored: a question reset and started again within a second is still another run."""
    return (started - _EPOCH) // timedelta(microseconds=1)


# ------------------------------------------------------------------ the code on the big screen
def code_for(question_id: int, started: datetime, closed: bool = False) -> str:
    return _seal("question-run", struct.pack(">IQB", question_id, _run(started), closed))


def read_code(token: str) -> int | None:
    """The question a genuine code belongs to, None for anything else. Whether it is the current one: is_current()."""
    body = _open("question-run", token, 13)
    return struct.unpack(">IQB", body)[0] if body else None


def is_current(token: str, question_id: int, started: datetime | None, closed: bool) -> bool:
    return started is not None and hmac.compare_digest(token.encode(), code_for(question_id, started, closed).encode())


# ------------------------------------------------------------------ the pass on the phone
def pass_for(user_id: int, question_id: int, started: datetime, at: datetime) -> str:
    return _seal("answer-pass", struct.pack(">IIQI", user_id, question_id, _run(started), _epoch(at)))


def read_pass(token: str, user_id: int) -> tuple[int, int, int] | None:
    """(question id, run of the question, issued) if the pass belongs to this person."""
    body = _open("answer-pass", token, 20)
    if body is None:
        return None
    uid, qid, run, issued = struct.unpack(">IIQI", body)
    return (qid, run, issued) if uid == user_id else None


def pass_is_current(run: int, issued: int, started: datetime | None, timed: bool, at: datetime) -> bool:
    """With a timer the question's own countdown decides; a question that was reset and started again needs a new scan."""
    return started is not None and run == _run(started) and (timed or _epoch(at) - issued <= SELF_PACED_PASS_S)
