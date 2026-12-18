"""Single-slot FIFO scheduler for llama-server inference calls."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from .errors import AppError


class InferenceScheduler:
    """Serializes inference calls and bounds the number of waiting callers."""

    def __init__(self, max_queue: int = 8):
        self._max_queue = max_queue
        self._sem = asyncio.Semaphore(1)
        self._guard = asyncio.Lock()
        self._waiting = 0

    @property
    def waiting(self) -> int:
        return self._waiting

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        async with self._guard:
            if self._waiting >= self._max_queue:
                raise AppError(
                    "busy",
                    f"The translation queue is full ({self._max_queue} requests waiting). Try again shortly.",
                    status=429,
                )
            self._waiting += 1
        try:
            await self._sem.acquire()
        except BaseException:
            async with self._guard:
                self._waiting -= 1
            raise
        async with self._guard:
            self._waiting -= 1
        try:
            yield
        finally:
            self._sem.release()
