"""In-process WebSocket hub.

Messages are hints ("something changed", "assessment started"): the database stays the only source of truth and every
screen also polls, so a lost message, a sleeping phone or a server restart can delay an update but never lose one.
The app runs as one process (Render free plan). With several processes, pushes would reach only the sockets of the
same process and the polling fallback would cover the rest.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import defaultdict

log = logging.getLogger("qr_intelliscan.realtime")
QUEUE_MAX = 200
PROJECTOR_ALIVE_S = 30


class Conn:
    def __init__(self, user_id: int, role: str, loop: asyncio.AbstractEventLoop):
        self.user_id, self.role, self.loop = user_id, role, loop
        self.queue: asyncio.Queue = asyncio.Queue(QUEUE_MAX)
        self.watching: set[int] = set()
        self.id = secrets.token_urlsafe(12)
        # Live camera. A participant's page: the attempt it films. A trainer's page: (assessment, person) it views.
        self.camera: int | None = None
        self.viewing: set[tuple[int, int]] = set()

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
        # Projector windows, by assessment. Never in by_user: they must not get a single private message.
        self.projectors: dict[int, set[Conn]] = defaultdict(set)
        self._seen: dict[int, dict[str, float]] = defaultdict(dict)

    def add(self, c: Conn) -> None:
        self.by_user[c.user_id].add(c)

    def remove(self, c: Conn) -> None:
        self.stop_viewing(c)
        self.set_camera(c, None)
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

    def stage_changed(self, assessment_id: int) -> None:
        """The presentation changed (question, phase, time). No content: every screen asks for what it may show."""
        for c in list(self.projectors.get(assessment_id, ())):
            c.push({"type": "stage"})
        self.to_watchers(assessment_id, {"type": "stage", "assessment_id": assessment_id})

    def projector_seen(self, aid: int, sid: str) -> None:
        new = sid not in self._seen[aid]
        self._seen[aid][sid] = time.monotonic()
        if new:                                           # "Projector connected" on the trainer's pages
            self.to_watchers(aid, {"type": "stage", "assessment_id": aid})

    def projector_gone(self, aid: int, sid: str) -> None:
        self._seen[aid].pop(sid, None)
        self.to_watchers(aid, {"type": "stage", "assessment_id": aid})

    def projector_count(self, aid: int) -> int:
        """Projector windows that asked for the presentation within the last half minute (they ask every 10 s)."""
        now, seen = time.monotonic(), self._seen.get(aid, {})
        for sid in [s for s, t in list(seen.items()) if now - t > PROJECTOR_ALIVE_S]:
            seen.pop(sid, None)
        return len(seen)

    def get(self, conn_id: str) -> Conn | None:
        return next((c for c in self._all() if c.id == conn_id), None)

    def cameras(self, aid: int, uid: int) -> list[Conn]:
        return [c for c in list(self.by_user.get(uid, ())) if c.camera == aid]

    def viewers(self, aid: int, uid: int) -> list[Conn]:
        return [c for c in self._all() if (aid, uid) in c.viewing]

    def set_camera(self, c: Conn, aid: int | None) -> None:
        """A participant's page began (aid) or stopped (None) filming."""
        old, c.camera = c.camera, aid
        if old != aid and (old or aid):
            self.to_watchers(aid or old, {"type": "camera", "assessment_id": aid or old, "user_id": c.user_id,
                                          "on": bool(aid)})

    def stop_viewing(self, c: Conn, aid: int | None = None) -> None:
        for a, uid in [x for x in c.viewing if aid is None or x[0] == aid]:
            c.viewing.discard((a, uid))
            for phone in self.cameras(a, uid):
                phone.push({"type": "rtc", "op": "bye", "assessment_id": a, "viewer": c.id})

    def stop_camera(self, aid: int, uid: int) -> None:
        """The attempt ended: nobody may view this person any longer, whatever the browsers do."""
        for c in self.cameras(aid, uid):
            c.camera = None
        for c in self._all():
            c.viewing.discard((aid, uid))
        self.to_watchers(aid, {"type": "camera", "assessment_id": aid, "user_id": uid, "on": False})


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
