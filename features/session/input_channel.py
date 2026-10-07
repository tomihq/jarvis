"""Exclusive input channel: voice and text never share a *processing* turn.

Modes:
  voice — mic only
  text  — HUD/keyboard only (no wake / no listen)
  both  — either may start a turn; only one runs at a time

Important: idle mic listening must NOT hold the turn lock. Otherwise every
typed follow-up fails with busy while state=listening. Lock only around
STT→agent (voice) or handle_user_text (text).
"""

from __future__ import annotations

import queue
import threading
from typing import Literal

InputMode = Literal["voice", "text", "both"]
INPUT_MODES: tuple[InputMode, ...] = ("voice", "text", "both")
TurnSource = Literal["voice", "text"]


class InputChannel:
    def __init__(self, *, mode: InputMode = "both") -> None:
        self._lock = threading.RLock()
        self._mode: InputMode = mode if mode in INPUT_MODES else "both"
        self._turn_source: TurnSource | None = None
        self._text_q: queue.Queue[str] = queue.Queue()
        self._session_request = threading.Event()

    @property
    def mode(self) -> InputMode:
        with self._lock:
            return self._mode

    def set_mode(self, mode: str) -> InputMode:
        normalized = (mode or "").strip().lower()
        if normalized not in INPUT_MODES:
            raise ValueError(f"invalid input mode: {mode!r}")
        with self._lock:
            self._mode = normalized  # type: ignore[assignment]
            current = self._mode
        return current

    def cycle_mode(self) -> InputMode:
        with self._lock:
            idx = INPUT_MODES.index(self._mode)
            self._mode = INPUT_MODES[(idx + 1) % len(INPUT_MODES)]
            return self._mode

    def allows_voice(self) -> bool:
        with self._lock:
            return self._mode in ("voice", "both")

    def allows_text(self) -> bool:
        with self._lock:
            return self._mode in ("text", "both")

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._turn_source is not None

    @property
    def turn_source(self) -> TurnSource | None:
        with self._lock:
            return self._turn_source

    def try_begin_turn(self, source: TurnSource) -> bool:
        """Acquire exclusive turn. Voice and text cannot overlap."""
        with self._lock:
            if source == "voice" and self._mode == "text":
                return False
            if source == "text" and self._mode == "voice":
                return False
            if self._turn_source is not None:
                return False
            self._turn_source = source
            return True

    def end_turn(self) -> None:
        with self._lock:
            self._turn_source = None

    def submit_text(self, text: str) -> dict:
        """Enqueue a keyboard/HUD line. Rejects if mode/busy forbids it."""
        cleaned = (text or "").strip()
        if not cleaned:
            return {"ok": False, "error": "empty"}
        with self._lock:
            if self._mode == "voice":
                return {"ok": False, "error": "text_disabled"}
            # One pending line max — never pile onto an in-flight turn.
            if self._turn_source is not None or not self._text_q.empty():
                return {"ok": False, "error": "busy"}
        self._text_q.put(cleaned)
        self._session_request.set()
        return {"ok": True}

    def has_text(self) -> bool:
        return not self._text_q.empty()

    def pop_text(self, *, timeout: float | None = None) -> str | None:
        try:
            if timeout is None:
                return self._text_q.get_nowait()
            return self._text_q.get(timeout=timeout)
        except queue.Empty:
            return None

    def request_session(self) -> None:
        self._session_request.set()

    def consume_session_request(self) -> bool:
        """True once if text (or mode) asked to open a session while idle."""
        if self._session_request.is_set():
            self._session_request.clear()
            return True
        return False

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "mode": self._mode,
                "busy": self._turn_source is not None,
                "turn_source": self._turn_source,
                "allows_voice": self._mode in ("voice", "both"),
                "allows_text": self._mode in ("text", "both"),
            }


# Process-wide channel (daemon + UI share this).
channel = InputChannel(mode="both")
