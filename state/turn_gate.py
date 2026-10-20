"""One in-flight turn. STOP is a no-op unless the turn is thinking or speaking."""

from __future__ import annotations

import threading
from typing import Literal

Phase = Literal["idle", "thinking", "speaking", "cancelling"]


class TurnGate:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._phase: Phase = "idle"
        self._turn_id = 0
        self._queued: str | None = None

    @property
    def phase(self) -> Phase:
        with self._lock:
            return self._phase

    @property
    def turn_id(self) -> int:
        with self._lock:
            return self._turn_id

    def matches(self, turn_id: int) -> bool:
        with self._lock:
            return self._phase != "idle" and turn_id == self._turn_id

    def start(self) -> int:
        with self._lock:
            self._turn_id += 1
            self._phase = "thinking"
            return self._turn_id

    def mark(self, turn_id: int, phase: Phase) -> bool:
        """Move thinking → speaking, or into cancelling. Stale ids are ignored."""
        if phase not in {"speaking", "cancelling", "thinking"}:
            return False
        with self._lock:
            if turn_id != self._turn_id or self._phase == "idle":
                return False
            if self._phase == "cancelling" and phase != "cancelling":
                return False
            self._phase = phase
            return True

    def request_stop(self, turn_id: int | None = None) -> bool:
        """STOP. Idle and cancelling are no-ops and write nothing."""
        with self._lock:
            if self._phase not in {"thinking", "speaking"}:
                return False
            if turn_id is not None and turn_id != self._turn_id:
                return False
            self._phase = "cancelling"
            return True

    @property
    def cancelled(self) -> bool:
        with self._lock:
            return self._phase == "cancelling"

    def begin_playback(self) -> None:
        """Audio continues the same turn after the model call has returned."""
        with self._lock:
            if self._phase == "idle":
                self._phase = "speaking"

    def end_playback(self) -> None:
        with self._lock:
            if self._phase in {"speaking", "cancelling"}:
                self._phase = "idle"

    def finish(self, turn_id: int) -> None:
        with self._lock:
            if turn_id != self._turn_id:
                return
            self._phase = "idle"

    def pop_queued(self) -> str | None:
        """Draft typed during cancelling, delivered once on idle."""
        with self._lock:
            if self._phase != "idle":
                return None
            queued = self._queued
            self._queued = None
            return queued

    def queue_send(self, text: str) -> bool:
        """Hold one draft while cancelling. Lost if the phase is not cancelling."""
        cleaned = (text or "").strip()
        if not cleaned:
            return False
        with self._lock:
            if self._phase != "cancelling":
                return False
            if self._queued is None:
                self._queued = cleaned
            return True


turn_gate = TurnGate()
