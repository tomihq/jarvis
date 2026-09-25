"""Runtime delivery tests: TTS path, no session Agent."""

from __future__ import annotations

from scheduling.delivery import (
    drain_system_events,
    reminder_speech,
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


def test_reminder_speech_prefixes_name():
    event = ReminderTriggered(
        job_id="j1",
        type="reminder",
        payload={"message": "Time to go for a run"},
    )
    assert reminder_speech(event) == "Hey Tom, Time to go for a run"
    assert reminder_speech(event, user_name="Tom") == (
        "Hey Tom, Time to go for a run"
    )


def test_reminder_speech_keeps_existing_greeting():
    event = ReminderTriggered(
        job_id="j1",
        type="reminder",
        payload={"message": "Hey — bathroom break"},
    )
    assert reminder_speech(event) == "Hey — bathroom break"


def test_drain_speaks_without_agent():
    queue = SystemEventQueue()
    queue.put(
        ReminderTriggered(
            job_id="j1",
            type="reminder",
            payload={"message": "Time to go to the bathroom"},
            require_unlocked=False,
        )
    )
    spoken: list[str] = []

    n = drain_system_events(
        queue,
        speak=spoken.append,
        probe=_UnlockedProbe(),
    )
    assert n == 1
    assert spoken == ["Hey Tom, Time to go to the bathroom"]


def test_locked_defers_to_pending():
    event = ReminderTriggered(
        job_id="j1",
        type="reminder",
        payload={"message": "later"},
        require_unlocked=True,
    )
    pending: list = []
    spoken: list = []
    ok = try_deliver_reminder(
        event,
        speak=spoken.append,
        probe=_LockedProbe(),
        pending=pending,
    )
    assert ok is False
    assert pending == [event]
    assert spoken == []


def test_system_queue_is_ephemeral():
    q = SystemEventQueue()
    q.put(ReminderTriggered(job_id="a", type="reminder", payload={}))
    assert q.get_nowait() is not None
    assert q.get_nowait() is None
