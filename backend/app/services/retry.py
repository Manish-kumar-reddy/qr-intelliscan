"""Bounded retries with exponential backoff and jitter.

Use only for operations that are safe to repeat (reads, idempotent calls). Writes that create records (attendance,
answers, bookings, accounts) are never retried automatically - they are protected by unique constraints instead.
"""
from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class RetryExhausted(Exception):
    def __init__(self, last: BaseException, attempts: int):
        super().__init__(str(last))
        self.last, self.attempts = last, attempts


def backoff_delays(attempts: int, base: float = 0.5, cap: float = 4.0) -> list[float]:
    """Delays between attempts: base, 2*base, 4*base ... capped, each with +-25 % jitter."""
    return [min(cap, base * 2 ** i) * random.uniform(0.75, 1.25) for i in range(max(0, attempts - 1))]


def call(fn: Callable[[], T], *, attempts: int = 3, base: float = 0.5, cap: float = 4.0,
         retry_if: Callable[[BaseException], bool] = lambda e: True,
         sleep: Callable[[float], None] = time.sleep) -> tuple[T, int]:
    """Run fn; on a retryable exception wait and try again, at most `attempts` times in total (hard limit 5).
    Returns (result, attempts_used). Raises RetryExhausted when every attempt failed, or the original exception
    immediately when it is not retryable."""
    attempts = max(1, min(attempts, 5))
    delays = backoff_delays(attempts, base, cap)
    for i in range(attempts):
        try:
            return fn(), i + 1
        except Exception as exc:                  # noqa: BLE001 - filtered by retry_if
            if not retry_if(exc):
                raise
            if i == attempts - 1:
                raise RetryExhausted(exc, attempts) from exc
            sleep(delays[i])
    raise AssertionError("unreachable")
