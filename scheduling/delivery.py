"""Runtime delivery of ReminderTriggered events (Agent + TTS).

DelayedJobService only emits events; this module owns user-facing delivery.
"""

from __future__ import annotations

from typing import Any, Callable

from scheduling.events import ReminderTriggered
from scheduling.execution_policy import SessionLockProbe, may_deliver
from scheduling.system_queue import SystemEventQueue


def _short(job_id: str) -> str:
    return job_id[:8] if job_id else "?"


def reminder_utterance(event: ReminderTriggered) -> str:
    message = str(event.payload.get("message") or "").strip()
    if not message:
        message = "You have a reminder."
    return (
        "[System reminder] Notify the user now. "
        f"Message: {message}"
    )


def try_deliver_reminder(
    event: ReminderTriggered,
    *,
    ask: Callable[[str], str],
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
) -> bool:
    """Deliver one reminder if policy allows.

    Returns True if delivered (or intentionally skipped without retry).
    Returns False if deferred to pending (e.g. PC locked).
    """
    job = _short(event.job_id)
    msg = str(event.payload.get("message") or "")[:64]

    if not may_deliver(
        require_unlocked=event.require_unlocked,
        require_user_present=event.require_user_present,
        probe=probe,
    ):
        print(
            f"[reminder] DEFER id={job} "
            f"(PC locked / policy) msg={msg!r}"
        )
        if pending is not None:
            pending.append(event)
        return False

    print(
        f"[reminder] DISPATCH id={job} → agent+TTS  msg={msg!r}"
    )
    text = reminder_utterance(event)
    response = ask(text)
    if add_transcript is not None:
        add_transcript("assistant", response)
    speak(response)
    preview = (response or "").replace("\n", " ")[:72]
    print(f"[reminder] DELIVERED id={job}  spoken={preview!r}")
    return True


def drain_system_events(
    queue: SystemEventQueue,
    *,
    ask: Callable[[str], str],
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
) -> int:
    """Deliver all currently queued ReminderTriggered events."""
    delivered = 0
    while True:
        event = queue.get_nowait()
        if event is None:
            break
        if not isinstance(event, ReminderTriggered):
            print(
                f"[reminder] ignore non-reminder event: "
                f"{type(event).__name__}"
            )
            continue
        if try_deliver_reminder(
            event,
            ask=ask,
            speak=speak,
            add_transcript=add_transcript,
            probe=probe,
            pending=pending,
        ):
            delivered += 1
    return delivered


def flush_pending_reminders(
    pending: list[ReminderTriggered],
    *,
    ask: Callable[[str], str],
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
) -> int:
    """Retry deferred reminders (e.g. after unlock)."""
    if not pending:
        return 0
    print(
        f"[reminder] flush deferred queue "
        f"({len(pending)} waiting)"
    )
    still: list[ReminderTriggered] = []
    delivered = 0
    for event in pending:
        if try_deliver_reminder(
            event,
            ask=ask,
            speak=speak,
            add_transcript=add_transcript,
            probe=probe,
            pending=still,
        ):
            delivered += 1
    pending.clear()
    pending.extend(still)
    return delivered
