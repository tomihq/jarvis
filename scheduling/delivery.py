"""Runtime delivery of ReminderTriggered events.

DelayedJobService only emits events. Delivery speaks the reminder text
directly (no session Agent) so chat history cannot derail the message.
"""

from __future__ import annotations

from typing import Any, Callable

from scheduling.events import ReminderTriggered
from scheduling.execution_policy import SessionLockProbe, may_deliver
from scheduling.system_queue import SystemEventQueue


def _short(job_id: str) -> str:
    return job_id[:8] if job_id else "?"


def reminder_speech(
    event: ReminderTriggered,
    *,
    user_name: str = "Tom",
) -> str:
    """Build the spoken line from the payload — no LLM."""
    message = str(event.payload.get("message") or "").strip()
    if not message:
        message = "you have a reminder."
    # Avoid "Hey Tom, Hey Tom, …" if the payload already greets.
    lower = message.casefold()
    if lower.startswith("hey ") or lower.startswith("hi "):
        return message
    name = (user_name or "Tom").strip() or "Tom"
    return f"Hey {name}, {message}"


def try_deliver_reminder(
    event: ReminderTriggered,
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
    user_name: str = "Tom",
) -> bool:
    """Deliver one reminder if policy allows.

    Returns True if delivered.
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

    line = reminder_speech(event, user_name=user_name)
    print(
        f"[reminder] DISPATCH id={job} → TTS  spoken={line!r}"
    )
    if add_transcript is not None:
        add_transcript("assistant", line)
    speak(line)
    print(f"[reminder] DELIVERED id={job}")
    return True


def drain_system_events(
    queue: SystemEventQueue,
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
    user_name: str = "Tom",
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
            speak=speak,
            add_transcript=add_transcript,
            probe=probe,
            pending=pending,
            user_name=user_name,
        ):
            delivered += 1
    return delivered


def flush_pending_reminders(
    pending: list[ReminderTriggered],
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    user_name: str = "Tom",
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
            speak=speak,
            add_transcript=add_transcript,
            probe=probe,
            pending=still,
            user_name=user_name,
        ):
            delivered += 1
    pending.clear()
    pending.extend(still)
    return delivered
