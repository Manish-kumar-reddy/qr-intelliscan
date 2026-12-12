"""In-process WebSocket hub.

Messages are hints ("something changed", "assessment started"): the database stays the only source of truth and every
screen also polls, so a lost message, a sleeping phone or a server restart can delay an update but never lose one.
The app runs as one process (Render free plan). With several processes, pushes would reach only the sockets of the
same process and the polling fallback would cover the rest.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

log = logging.getLogger("qr_intelliscan.realtime")
QUEUE_MAX = 200


class Conn:
    def __init__(self, user_id: int, role: str, loop: asyncio.AbstractEventLoop):
        self.user_id, self.role, self.loop = user_id, role, loop
        self.queue: asyncio.Queue = asyncio.Queue(QUEUE_MAX)
        self.watching: set[int] = set()

    def push(self, msg: dict) -> None:
        def put():
            try:
                self.queue.put_nowait(msg)
            except asyncio.QueueFull:            # a stalled client: it will catch up by polling
                log.info("Dropped a realtime message for user %s", self.user_id)
        try:
            self.loop.call_soon_threadsafe(put)
        except RuntimeError:                     # the loop is closing
            pass


class Hub:
    def __init__(self):
        self.by_user: dict[int, set[Conn]] = defaultdict(set)

    def add(self, c: Conn) -> None:
        self.by_user[c.user_id].add(c)

    def remove(self, c: Conn) -> None:
        self.by_user[c.user_id].discard(c)
        if not self.by_user[c.user_id]:
            self.by_user.pop(c.user_id, None)

    def _all(self) -> list[Conn]:
        return [c for conns in list(self.by_user.values()) for c in list(conns)]

    def online(self) -> set[int]:
        return set(self.by_user)

    def to_user(self, user_id: int, msg: dict) -> None:
        for c in list(self.by_user.get(user_id, ())):
            c.push(msg)

    def to_users(self, user_ids, msg: dict) -> int:
        n = 0
        for uid in user_ids:
            if uid in self.by_user:
                self.to_user(uid, msg)
                n += 1
        return n

    def to_watchers(self, assessment_id: int, msg: dict) -> None:
        for c in self._all():
            if assessment_id in c.watching:
                c.push(msg)


hub = Hub()


def after_commit(db, fn) -> None:
    """Queue a push to be sent by commit() - never announce something that was rolled back."""
    db.info.setdefault("qris_push", []).append(fn)


def commit(db) -> None:
    try:
        db.commit()
    except Exception:
        db.info.pop("qris_push", None)
        raise
    for fn in db.info.pop("qris_push", []):
        try:
            fn()
        except Exception:
            log.exception("Realtime push failed")
