"""Signed codes for the format "one QR code per question".

Nothing is stored. The QR on the big screen names the question and a 30-second time slot, signed with the server's
secret. The projector always shows the code of the current slot, so a photo of it stops working after 60 to 90 seconds.
A code proves only that somebody saw the screen just now. Person, assessment, question and time are checked separately,
when it is scanned and again when the answer is confirmed.

After a successful scan the phone gets a "pass": the same kind of signature, bound to this person and this run of the
question. It lets them think longer than a code lives without scanning again.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import struct
from datetime import datetime, timezone

from ..config import get_settings

SLOT_S = 30
OLDER = 2                        # how many earlier slots are still accepted (slow phone, slow projector)
SELF_PACED_PASS_S = 30 * 60      # without a question timer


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


# ------------------------------------------------------------------ the code on the big screen
def code_for(question_id: int, at: datetime) -> str:
    return _seal("question-code", struct.pack(">II", question_id, _epoch(at) // SLOT_S))


def read_code(token: str, at: datetime) -> tuple[int, bool] | None:
    """(question id, still valid) of a genuine code, None for anything else."""
    body = _open("question-code", token, 8)
    if body is None:
        return None
    qid, slot = struct.unpack(">II", body)
    return qid, 0 <= _epoch(at) // SLOT_S - slot <= OLDER


# ------------------------------------------------------------------ the pass on the phone
def _run(opened_at: datetime | None) -> int:
    return _epoch(opened_at) if opened_at else 0


def pass_for(user_id: int, question_id: int, opened_at: datetime | None, at: datetime) -> str:
    return _seal("answer-pass", struct.pack(">IIII", user_id, question_id, _run(opened_at), _epoch(at)))


def read_pass(token: str, user_id: int) -> tuple[int, int, int] | None:
    """(question id, run of the question, issued) if the pass belongs to this person."""
    body = _open("answer-pass", token, 16)
    if body is None:
        return None
    uid, qid, run, issued = struct.unpack(">IIII", body)
    return (qid, run, issued) if uid == user_id else None


def pass_is_current(run: int, issued: int, opened_at: datetime | None, timed: bool, at: datetime) -> bool:
    """With a timer the question's own countdown decides; a question that was reset and started again needs a new scan."""
    return run == _run(opened_at) if timed else _epoch(at) - issued <= SELF_PACED_PASS_S
