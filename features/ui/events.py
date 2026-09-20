"""Thread-safe event bus for the Jarvis UI."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

Listener = Callable[[dict[str, Any]], None]

VALID_STATES = frozenset({"idle", "listening", "thinking", "speaking"})


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._listeners: list[Listener] = []
        self._state = "idle"
        self._resume_state = "listening"
        self._session_active = False
        self._messages: list[dict[str, str]] = []
        self._spotify: dict[str, Any] | None = None

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def emit(self, event_type: str, **payload: Any) -> None:
        event = {"type": event_type, **payload}
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                pass

    def set_state(self, state: str) -> None:
        if state not in VALID_STATES:
            return
        with self._lock:
            if state != "speaking":
                self._resume_state = state
            self._state = state
        self.emit("state", state=state)

    def begin_speak(self) -> None:
        with self._lock:
            if self._state != "speaking":
                self._resume_state = self._state
            self._state = "speaking"
        self.emit("state", state="speaking")

    def end_speak(self) -> None:
        with self._lock:
            resume = self._resume_state if self._session_active else "idle"
            self._state = resume
        self.emit("state", state=resume)

    def set_session(self, active: bool) -> None:
        with self._lock:
            self._session_active = active
            if not active:
                self._messages.clear()
                self._resume_state = "idle"
                self._state = "idle"
        self.emit("session", active=active)
        if not active:
            self.emit("history", messages=[])
            self.emit("state", state="idle")

    def add_transcript(self, role: str, text: str) -> None:
        if not text:
            return
        message = {"role": role, "text": text}
        with self._lock:
            self._messages.append(message)
            # Keep UI history bounded similarly to SessionMemory.
            if len(self._messages) > 40:
                self._messages = self._messages[-40:]
        self.emit("transcript", role=role, text=text)

    def set_spotify(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._spotify = dict(payload)
        self.emit("spotify", **payload)

    def emit_scene(self, action: str, **payload: Any) -> dict[str, Any]:
        """Broadcast a HUD scene action (spawn / remove / update / reset_layout)."""
        event = {"action": action, **payload}
        self.emit("scene", **event)
        return {"type": "scene", **event}

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            events: list[dict[str, Any]] = [
                {
                    "type": "session",
                    "active": self._session_active,
                },
                {
                    "type": "state",
                    "state": self._state,
                },
                {
                    "type": "history",
                    "messages": list(self._messages),
                },
            ]
            if self._spotify is not None:
                events.append({"type": "spotify", **self._spotify})
            return events

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def session_active(self) -> bool:
        with self._lock:
            return self._session_active


bus = EventBus()
