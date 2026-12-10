"""Small in-memory sliding-window rate limiter (per process), used for public and AI endpoints."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException


class Limiter:
    def __init__(self, limit: int, window_s: int, message: str):
        self.limit, self.window, self.message = limit, window_s, message
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key: str) -> None:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                wait = int(self.window - (now - q[0])) + 1
                raise HTTPException(429, f"{self.message} Try again in about {max(1, wait // 60) if wait >= 60 else wait}"
                                         f" {'minute(s)' if wait >= 60 else 'seconds'}.")
            q.append(now)

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()


assistant_limit = Limiter(20, 600, "You have asked the assistant many questions in a short time.")
ticket_limit = Limiter(10, 3600, "You have raised many tickets in the last hour.")
access_request_limit = Limiter(5, 3600, "Too many account-help requests from this network.")
client_error_limit = Limiter(60, 60, "Too many error reports.")
analysis_limit = Limiter(10, 600, "Too many AI analyses in a short time.")
feedback_limit = Limiter(10, 3600, "You have sent a lot of feedback in the last hour.")
