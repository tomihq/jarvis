"""Runtime delivery of ReminderTriggered events.

Immediate delivery (PC unlocked at fire time): speak the reminder TTS.
Deferred (PC locked): hold events; on unlock speak a concrete recovery
brief of overdue items — do NOT replay the original reminder TTS
automatically, and do NOT ask "want me to go over them?" without content.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from scheduling.events import ReminderTriggered
from scheduling.execution_policy import SessionLockProbe, may_deliver
from scheduling.system_queue import SystemEventQueue
from state.delivery_ledger import DeliveryLedger
from state.task_reminder_use_cases import (
    OverdueIntention,
    format_overdue_recovery_speech,
)


def _short(job_id: str) -> str:
    return job_id[:8] if job_id else "?"


def reminder_speech(
    event: ReminderTriggered,
    *,
    user_name: str = "friend",
) -> str:
    """Build the spoken line from the payload — no LLM."""
    message = str(event.payload.get("message") or "").strip()
    if not message:
        message = "you have a reminder."
    # Avoid "Hey <name>, Hey <name>, …" if the payload already greets.
    lower = message.casefold()
    if lower.startswith("hey ") or lower.startswith("hi "):
        return message
    name = (user_name or "friend").strip() or "friend"
    return f"Hey {name}, {message}"


def deferred_as_intentions(
    pending: Sequence[ReminderTriggered],
) -> list[OverdueIntention]:
    """Map deferred FIRE events into OverdueIntention for brief merge.

    Used for standalone nudges (no task_id) that
    ``get_overdue_intentions`` excludes. Task-linked deferred events
    are normally already covered by the durable overdue query.
    """
    out: list[OverdueIntention] = []
    for event in pending:
        msg = str((event.payload or {}).get("message") or "").strip()
        out.append(
            OverdueIntention(
                task_id=event.task_id or "",
                task_title="",
                reminder_id=event.job_id,
                originally_due_at="",
                message=msg,
            )
        )
    return out


def recovery_brief_speech(
    items: Sequence[OverdueIntention],
    *,
    user_name: str = "friend",
) -> str:
    """Concrete recovery TTS from overdue / deferred items."""
    return format_overdue_recovery_speech(items, user_name=user_name)


# Back-compat alias for older call sites / tests.
def recovery_offer_speech(
    *,
    deferred_count: int = 0,
    overdue: Sequence[OverdueIntention] | None = None,
    user_name: str = "friend",
) -> str:
    """Deprecated name — prefer recovery_brief_speech.

    If overdue is empty but deferred_count > 0, synthesizes placeholder
    standalone intentions so count-only callers still get a concrete line.
    """
    items = list(overdue or [])
    if not items and deferred_count > 0:
        items = [
            OverdueIntention(
                task_id="",
                task_title="",
                reminder_id=f"deferred-{i}",
                originally_due_at="",
                message="a reminder",
            )
            for i in range(deferred_count)
        ]
    return recovery_brief_speech(items, user_name=user_name)


def _specialist_speech(
    event: ReminderTriggered,
    *,
    user_name: str,
    cfg: dict | None,
) -> str:
    """Run specialist_job payload and build a spoken line."""
    from tools.specialist_tools import execute_specialist_job_payload

    result = execute_specialist_job_payload(
        dict(event.payload or {}),
        cfg=cfg,
    )
    name = (user_name or "friend").strip() or "friend"
    role = str((event.payload or {}).get("role") or "specialist")
    if result.get("ok"):
        summary = str(result.get("summary") or "").strip()
        if not summary:
            summary = "I finished looking, but had nothing solid to say."
        open_q = result.get("open_questions") or []
        gap = ""
        if isinstance(open_q, list):
            for item in open_q:
                text = str(item or "").strip()
                if text:
                    gap = text
                    break
        if gap:
            return (
                f"Hey {name}, here's what I found: {summary} "
                f"One thing still open: {gap}"
            )
        return f"Hey {name}, here's what I found: {summary}"
    err = str(result.get("error") or "unknown error")
    return f"Hey {name}, I couldn't finish looking into that: {err}"


def try_deliver_reminder(
    event: ReminderTriggered,
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
    user_name: str = "friend",
    ledger: DeliveryLedger | None = None,
    cfg: dict | None = None,
) -> bool:
    """Deliver one reminder/specialist job if policy allows.

    Returns True if delivered (or skipped as already spoken — still counts
    as handled for the queue).
    Returns False if deferred to pending (e.g. PC locked).
    """
    job = _short(event.job_id)
    msg = str(event.payload.get("message") or "")[:64]
    is_specialist = (event.type or "") == "specialist_job"

    if ledger is not None and ledger.was_spoken(event.job_id):
        print(
            f"[reminder] SKIP_DUP id={job} "
            f"(already spoken; ledger bound) msg={msg!r}"
        )
        return True

    if not may_deliver(
        require_unlocked=event.require_unlocked,
        require_user_present=event.require_user_present,
        probe=probe,
    ):
        print(
            f"[reminder] DEFER id={job} "
            f"(PC locked / policy) msg={msg!r}"
        )
        if pending is not None and event not in pending:
            pending.append(event)
        return False

    if is_specialist:
        line = _specialist_speech(event, user_name=user_name, cfg=cfg)
        print(f"[specialist] DISPATCH id={job} → TTS  spoken={line!r}")
    else:
        line = reminder_speech(event, user_name=user_name)
        print(
            f"[reminder] DISPATCH id={job} → TTS  spoken={line!r}"
        )
    if add_transcript is not None:
        add_transcript("assistant", line)
    speak(line)
    if ledger is not None:
        ledger.mark_spoken(event.job_id)
    print(f"[reminder] DELIVERED id={job}")
    return True


def drain_system_events(
    queue: SystemEventQueue,
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    pending: list[ReminderTriggered] | None = None,
    user_name: str = "friend",
    ledger: DeliveryLedger | None = None,
    cfg: dict | None = None,
) -> int:
    """Deliver unlocked fires; defer locked ones into pending."""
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
            ledger=ledger,
            cfg=cfg,
        ):
            delivered += 1
    return delivered


def offer_deferred_recovery(
    pending: list[ReminderTriggered],
    *,
    speak: Callable[[str], Any],
    add_transcript: Callable[[str, str], Any] | None = None,
    probe: SessionLockProbe | None = None,
    user_name: str = "friend",
    overdue: Sequence[OverdueIntention] | None = None,
    on_spoken: Callable[[str], Any] | None = None,
    ledger: DeliveryLedger | None = None,
) -> int:
    """After unlock: speak a concrete overdue brief (not a vague offer).

    Requires non-empty ``pending`` (deferred fires). Durable ``overdue``
    enriches labels; deferred standalone events fill gaps. Invokes
    ``on_spoken`` with the same line before clearing ``pending``. If
    still locked, leaves pending untouched and returns 0.
    """
    if not pending:
        return 0

    # All deferred items used require_unlocked=True in practice; check once.
    if not may_deliver(
        require_unlocked=True,
        require_user_present=False,
        probe=probe,
    ):
        return 0

    # Specialist jobs are not part of the overdue reminder brief; keep them
    # in ``pending`` for a later try_deliver_reminder pass.
    reminder_pending = [
        e for e in pending if (e.type or "reminder") != "specialist_job"
    ]
    if not reminder_pending:
        return 0

    # Prefer durable overdue; merge deferred for standalone-only fires.
    items = list(overdue or [])
    seen = {item.reminder_id for item in items}
    for item in deferred_as_intentions(reminder_pending):
        if item.reminder_id in seen:
            continue
        items.append(item)
        seen.add(item.reminder_id)

    if not items:
        items = deferred_as_intentions(reminder_pending)

    # Drop jobs already spoken (bound duplicate-speak on recovery path).
    if ledger is not None:
        still: list[ReminderTriggered] = []
        for event in pending:
            if ledger.was_spoken(event.job_id):
                print(
                    f"[reminder] SKIP_DUP recovery id={_short(event.job_id)}"
                )
                continue
            still.append(event)
        pending[:] = still
        reminder_pending = [
            e
            for e in pending
            if (e.type or "reminder") != "specialist_job"
        ]
        if not reminder_pending:
            return 0
        items = [i for i in items if i.reminder_id not in ledger.spoken_ids()]
        if not items:
            items = deferred_as_intentions(reminder_pending)

    line = recovery_brief_speech(items, user_name=user_name)
    if not line:
        # Clear only reminder events; leave specialist_job entries.
        pending[:] = [
            e for e in pending if (e.type or "") == "specialist_job"
        ]
        return 0

    count = len(reminder_pending)
    if on_spoken is not None:
        on_spoken(line)
    print(f"[reminder] RECOVERY BRIEF → TTS  spoken={line!r}")
    if add_transcript is not None:
        add_transcript("assistant", line)
    speak(line)
    if ledger is not None:
        for event in reminder_pending:
            ledger.mark_spoken(event.job_id)
    pending[:] = [
        e for e in pending if (e.type or "") == "specialist_job"
    ]
    print(f"[reminder] RECOVERY SPOKEN count={count}")
    return count
