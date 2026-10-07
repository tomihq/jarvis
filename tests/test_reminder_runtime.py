"""Runtime delivery tests: immediate TTS vs unlock recovery brief."""

from __future__ import annotations

from scheduling.delivery import (
    drain_system_events,
    offer_deferred_recovery,
    recovery_brief_speech,
    recovery_offer_speech,
    reminder_speech,
    try_deliver_reminder,
)
from scheduling.events import ReminderTriggered
from scheduling.execution_policy import SessionLockProbe
from scheduling.system_queue import SystemEventQueue
from state.task_reminder_use_cases import OverdueIntention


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
    assert reminder_speech(event, user_name="Tom") == (
        "Hey Tom, Time to go for a run"
    )


def test_drain_speaks_when_unlocked():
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
        user_name="Tom",
    )
    assert n == 1
    assert spoken == ["Hey Tom, Time to go to the bathroom"]


def test_locked_defers_without_speaking():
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


def test_unlock_speaks_concrete_brief_does_not_replay_payload():
    pending = [
        ReminderTriggered(
            job_id="j1",
            type="reminder",
            payload={"message": "Time to go to the bathroom"},
            require_unlocked=True,
        )
    ]
    spoken: list[str] = []
    remembered: list[str] = []
    n = offer_deferred_recovery(
        pending,
        speak=spoken.append,
        probe=_UnlockedProbe(),
        overdue=[
            OverdueIntention(
                task_id="t1",
                task_title="Salir a correr",
                reminder_id="j1",
                originally_due_at="2026-09-25T19:00:00-03:00",
                message="Time to go to the bathroom",
            )
        ],
        on_spoken=remembered.append,
    )
    assert n == 1
    assert pending == []
    assert len(spoken) == 1
    assert "Salir a correr" in spoken[0]
    assert "planned earlier" in spoken[0]
    assert "Want me to go over" not in spoken[0]
    assert "Time to go to the bathroom" not in spoken[0]
    assert remembered == spoken


def test_recovery_stays_pending_if_still_locked():
    pending = [
        ReminderTriggered(
            job_id="j1",
            type="reminder",
            payload={"message": "x"},
            require_unlocked=True,
        )
    ]
    spoken: list[str] = []
    n = offer_deferred_recovery(
        pending,
        speak=spoken.append,
        probe=_LockedProbe(),
    )
    assert n == 0
    assert len(pending) == 1
    assert spoken == []


def test_recovery_brief_speech_lists_titles():
    line = recovery_brief_speech(
        [
            OverdueIntention(
                task_id="t1",
                task_title="Salir a correr",
                reminder_id="j1",
                originally_due_at="2026-09-25T19:00:00-03:00",
            ),
            OverdueIntention(
                task_id="t2",
                task_title="Comprar leche",
                reminder_id="j2",
                originally_due_at="2026-09-25T20:00:00-03:00",
            ),
        ],
        user_name="Tom",
    )
    assert "2 things planned earlier" in line
    assert "Salir a correr" in line
    assert "Comprar leche" in line
    assert "Want me to go over" not in line


def test_recovery_offer_speech_standalone():
    line = recovery_offer_speech(deferred_count=2, user_name="Tom")
    assert "2 things planned earlier" in line
    assert "a reminder" in line


def test_standalone_deferred_uses_message_label():
    pending = [
        ReminderTriggered(
            job_id="j9",
            type="reminder",
            payload={"message": "Stretch your back"},
            require_unlocked=True,
        )
    ]
    spoken: list[str] = []
    n = offer_deferred_recovery(
        pending,
        speak=spoken.append,
        probe=_UnlockedProbe(),
        overdue=[],
    )
    assert n == 1
    assert "Stretch your back" in spoken[0]
    assert pending == []


def test_system_queue_is_ephemeral():
    q = SystemEventQueue()
    q.put(ReminderTriggered(job_id="a", type="reminder", payload={}))
    assert q.get_nowait() is not None
    assert q.get_nowait() is None
