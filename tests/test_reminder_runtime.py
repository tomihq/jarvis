"""Runtime delivery tests: scheduler emits events; does not call TTS."""

from __future__ import annotations

from scheduling.delivery import (
    drain_system_events,
    reminder_utterance,
    try_deliver_reminder,
)
from scheduling.events import ReminderTriggered
from scheduling.execution_policy import SessionLockProbe
from scheduling.system_queue import SystemEventQueue


class _LockedProbe(SessionLockProbe):
    def is_unlocked(self) -> bool:
        return False


class _UnlockedProbe(SessionLockProbe):
    def is_unlocked(self) -> bool:
        return True


def test_reminder_utterance_keeps_payload():
    event = ReminderTriggered(
        job_id="j1",
        type="reminder",
        payload={"message": "Es hora de salir a correr"},
    )
    text = reminder_utterance(event)
    assert "Es hora de salir a correr" in text
    assert "[System reminder]" in text


def test_drain_calls_ask_not_from_scheduler():
    queue = SystemEventQueue()
    queue.put(
        ReminderTriggered(
            job_id="j1",
            type="reminder",
            payload={"message": "go"},
            require_unlocked=False,
        )
    )
    spoken: list[str] = []
    asked: list[str] = []

    def ask(text: str) -> str:
        asked.append(text)
        return "Hey Tom, es hora de salir a correr."

    n = drain_system_events(
        queue,
        ask=ask,
        speak=spoken.append,
        probe=_UnlockedProbe(),
    )
    assert n == 1
    assert asked and "go" in asked[0]
    assert spoken == ["Hey Tom, es hora de salir a correr."]


def test_locked_defers_to_pending():
    event = ReminderTriggered(
        job_id="j1",
        type="reminder",
        payload={"message": "later"},
        require_unlocked=True,
    )
    pending: list = []
    asked: list = []
    ok = try_deliver_reminder(
        event,
        ask=lambda t: asked.append(t) or "x",
        speak=lambda t: None,
        probe=_LockedProbe(),
        pending=pending,
    )
    assert ok is False
    assert pending == [event]
    assert asked == []


def test_system_queue_is_ephemeral():
    q = SystemEventQueue()
    q.put(ReminderTriggered(job_id="a", type="reminder", payload={}))
    assert q.get_nowait() is not None
    assert q.get_nowait() is None
