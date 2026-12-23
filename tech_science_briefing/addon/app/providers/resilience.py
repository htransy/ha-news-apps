"""Retry có backoff lũy thừa và cầu dao (circuit breaker) đơn giản."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable

from .base import ProviderError

LOG = logging.getLogger(__name__)

MAX_WAIT = 60.0


# Máy chủ vẫn sống, chỉ là trang này không dùng được: không tính vào ngắt mạch.
NOT_AN_OUTAGE = {"ROBOTS_DISALLOWED", "MIME_BLOCKED", "TOO_LARGE", "HTTP_404", "HTTP_410",
                 "URL_BLOCKED", "TOO_MANY_REDIRECTS"}


class CircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown: float = 300.0,
                 clock: Callable[[], float] = time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures = 0
        self.opened_at: float | None = None
        self.last_error = ""

    @property
    def is_open(self) -> bool:
        return self.opened_at is not None and self.clock() - self.opened_at < self.cooldown

    def check(self) -> None:
        if self.is_open:
            raise ProviderError("CIRCUIT_OPEN", self.last_error)

    def success(self) -> None:
        self.failures, self.opened_at = 0, None

    def failure(self, code: str) -> None:
        self.failures += 1
        self.last_error = code
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


async def with_retry[T](call: Callable[[], Awaitable[T]], *, retries: int, breaker: CircuitBreaker,
                     sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> T:
    breaker.check()
    attempt = 0
    while True:
        try:
            result = await call()
        except ProviderError as err:
            if err.retryable and attempt < retries:
                wait = err.retry_after if err.retry_after is not None else 2.0 ** attempt
                wait = min(MAX_WAIT, wait) + random.uniform(0, 0.5)  # noqa: S311  # nosec B311
                LOG.warning("%s, thử lại sau %.1f giây", err.code, wait)
                attempt += 1
                await sleep(wait)
                continue
            if err.code not in NOT_AN_OUTAGE:
                breaker.failure(err.code)
            raise
        breaker.success()
        return result
