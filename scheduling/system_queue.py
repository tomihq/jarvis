"""In-process delivery queue. Ephemeral — not durable truth.

DelayedJobStore is the durable source of truth. On process death this
queue vanishes; startup recovery re-emits missed pending jobs.
"""

from __future__ import annotations

import queue
from typing import Any


class SystemEventQueue:
    def __init__(self) -> None:
        self._q: queue.Queue[Any] = queue.Queue()

    def put(self, event: Any) -> None:
        self._q.put(event)

    def get(self, *, timeout: float | None = None) -> Any:
        return self._q.get(timeout=timeout)

    def get_nowait(self) -> Any | None:
        try:
            return self._q.get_nowait()
        except queue.Empty:
            return None

    def empty(self) -> bool:
        return self._q.empty()
