"""Logical atomicity for Task + DelayedJob pairs.

TaskStore and DelayedJobStore remain independent (no cross-calls).
These use-cases coordinate both. JSON files have no real cross-file
transaction — create compensates on job failure; complete relies on
cancel_for_task + startup reconcile + pre-trigger Task reads.

Also pure read use-cases such as overdue intentions (no scheduler / TTS).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, Sequence

from features.plain_text import plain_title
from state.delayed_job_store import DelayedJobStore
from state.models import DelayedJob, Task
from state.task_store import TaskStore


class _Notifyable(Protocol):
    def notify_jobs_changed(self) -> None: ...


@dataclass(frozen=True)
class OverdueIntention:
    """Open Task (or standalone nudge) whose reminder fire_at is past.

    Reminder overdue ≠ Task completed. Recovery may surface these to the
    user; it must not auto-complete the Task.
    """

    task_id: str
    task_title: str
    reminder_id: str
    originally_due_at: str
    message: str = ""

    def label(self) -> str:
        """Spoken label: prefer task title, else reminder message."""
        title = (self.task_title or "").strip()
        if title:
            return title
        msg = (self.message or "").strip()
        return msg or "a reminder"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_title": self.task_title,
            "reminder_id": self.reminder_id,
            "originally_due_at": self.originally_due_at,
            "message": self.message,
        }


def _parse_fire_at(fire_at: str) -> datetime:
    stamp = datetime.fromisoformat(fire_at)
    if stamp.tzinfo is None:
        stamp = stamp.astimezone()
    return stamp


def create_task_with_reminder(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    *,
    title: str,
    message: str,
    fire_at: str,
    tags: list[str] | None = None,
    source: str = "general",
    require_unlocked: bool = True,
    require_user_present: bool = False,
    service: _Notifyable | None = None,
) -> tuple[Task, DelayedJob]:
    """Create Task then DelayedJob. Compensate Task if job create fails."""
    cleaned_message = plain_title(message) or plain_title(title) or message
    task = tasks.create(
        title,
        due=fire_at,
        tags=tags,
        source=source,
    )
    try:
        job = jobs.create(
            type="reminder",
            fire_at=fire_at,
            payload={"message": cleaned_message},
            task_id=task.id,
            require_unlocked=require_unlocked,
            require_user_present=require_user_present,
        )
    except Exception:
        tasks.cancel(task.id)
        raise

    if service is not None:
        service.notify_jobs_changed()
    return task, job


def complete_task_and_cancel_reminder(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    task_id: str,
    *,
    service: _Notifyable | None = None,
) -> tuple[Task | None, list[DelayedJob]]:
    """Complete Task then cancel linked reminders + notify scheduler."""
    task = tasks.complete(task_id)
    cancelled = jobs.cancel_for_task(task_id)
    if service is not None:
        service.notify_jobs_changed()
    return task, cancelled


def cancel_task_and_cancel_reminder(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    task_id: str,
    *,
    service: _Notifyable | None = None,
) -> tuple[Task | None, list[DelayedJob]]:
    """Cancel Task then cancel linked reminders + notify scheduler."""
    task = tasks.cancel(task_id)
    cancelled = jobs.cancel_for_task(task_id)
    if service is not None:
        service.notify_jobs_changed()
    return task, cancelled


def create_reminder_only(
    jobs: DelayedJobStore,
    *,
    message: str,
    fire_at: str,
    task_id: str | None = None,
    require_unlocked: bool = True,
    require_user_present: bool = False,
    service: _Notifyable | None = None,
) -> DelayedJob:
    """Schedule a reminder without creating a Task."""
    cleaned_message = plain_title(message) or message.strip()
    job = jobs.create(
        type="reminder",
        fire_at=fire_at,
        payload={"message": cleaned_message},
        task_id=task_id,
        require_unlocked=require_unlocked,
        require_user_present=require_user_present,
    )
    if service is not None:
        service.notify_jobs_changed()
    return job


def get_overdue_intentions(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    *,
    now: datetime | None = None,
) -> list[OverdueIntention]:
    """Return open Tasks whose linked reminder fire_at is already past.

    Pure read — no scheduler, TTS, unlock, or LLM.

    Rules:
    - Task COMPLETED / CANCELLED → excluded
    - Task OPEN + reminder in the future → excluded
    - Task OPEN + reminder fire_at <= now → included
    - Task OPEN with no linked reminder → excluded
    - Standalone reminders (no task_id) → excluded

    Reminder status (pending/triggered) does not change Task status;
    overdue means only that fire_at has passed. Cancelled reminders are
    skipped so an explicit cancel of the nudge is not treated as a
    recovery candidate for that same notify event.
    """
    clock = now or datetime.now().astimezone()
    if clock.tzinfo is None:
        clock = clock.astimezone()

    open_by_id = {t.id: t for t in tasks.list(status="open")}
    if not open_by_id:
        return []

    out: list[OverdueIntention] = []
    for job in jobs.list(status=None):
        if job.type != "reminder":
            continue
        if not job.task_id:
            continue
        if job.status == "cancelled":
            continue
        task = open_by_id.get(job.task_id)
        if task is None:
            continue
        try:
            fire_at = _parse_fire_at(job.fire_at)
        except ValueError:
            continue
        if fire_at > clock:
            continue
        payload_msg = str((job.payload or {}).get("message") or "").strip()
        out.append(
            OverdueIntention(
                task_id=task.id,
                task_title=task.title,
                reminder_id=job.id,
                originally_due_at=job.fire_at,
                message=payload_msg,
            )
        )

    out.sort(key=lambda item: item.originally_due_at)
    return out


def build_overdue_recovery_brief(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    *,
    now: datetime | None = None,
    deferred: Sequence[OverdueIntention] | None = None,
) -> list[OverdueIntention]:
    """Durable overdue intentions plus optional deferred standalone nudges.

    Pure read — no scheduler, TTS, unlock, or LLM. Deduplicates by
    ``reminder_id`` (store wins over deferred). Does not complete Tasks.
    """
    overdue = get_overdue_intentions(tasks, jobs, now=now)
    by_id = {item.reminder_id: item for item in overdue}
    for item in deferred or ():
        if not item.reminder_id:
            continue
        if item.reminder_id in by_id:
            continue
        by_id[item.reminder_id] = item
    out = list(by_id.values())
    out.sort(key=lambda item: item.originally_due_at or item.reminder_id)
    return out


def format_overdue_recovery_speech(
    items: Sequence[OverdueIntention],
    *,
    user_name: str = "friend",
) -> str:
    """Concrete recovery line listing overdue labels — no offer question."""
    items = list(items or [])
    if not items:
        return ""
    name = (user_name or "friend").strip() or "friend"
    labels = [item.label() for item in items]
    if len(labels) == 1:
        return (
            f"Hey {name}, you had something planned earlier: "
            f"{labels[0]}."
        )
    shown = labels[:5]
    body = "; ".join(shown)
    if len(labels) > 5:
        body += f"; and {len(labels) - 5} more"
    return (
        f"Hey {name}, you had {len(labels)} things planned earlier: "
        f"{body}."
    )


def reschedule_reminder(
    jobs: DelayedJobStore,
    reminder_id: str,
    fire_at: str,
    *,
    service: _Notifyable | None = None,
) -> DelayedJob | None:
    """Move a reminder's fire_at; Task (if any) is unchanged.

    Sets status back to pending so a previously triggered job can fire
    again. Returns None if the job is missing or cancelled.
    """
    job = jobs.reschedule(reminder_id, fire_at)
    if job is not None and service is not None:
        service.notify_jobs_changed()
    return job


def reschedule_task_reminder(
    tasks: TaskStore,
    jobs: DelayedJobStore,
    task_id: str,
    fire_at: str,
    *,
    now: datetime | None = None,
    service: _Notifyable | None = None,
) -> tuple[Task | None, DelayedJob | None, str | None]:
    """Reschedule the reminder linked to an open Task.

    Preferred domain entry for "remind me about that tomorrow" —
    the Task stays the same; only DelayedJob.fire_at changes.

    Returns (task, job, error). error is set on failure.
    """
    task = tasks.get(task_id)
    if task is None:
        return None, None, f"Unknown task id: {task_id}"
    if task.status != "open":
        return (
            task,
            None,
            f"Task is not open (status={task.status})",
        )

    linked = [
        j
        for j in jobs.list_for_task(task_id)
        if j.type == "reminder"
    ]
    if not linked:
        return task, None, "No reminder linked to this task"

    if len(linked) == 1:
        chosen = linked[0]
    else:
        clock = now or datetime.now().astimezone()
        if clock.tzinfo is None:
            clock = clock.astimezone()
        overdue = []
        for j in linked:
            try:
                if _parse_fire_at(j.fire_at) <= clock:
                    overdue.append(j)
            except ValueError:
                continue
        if len(overdue) == 1:
            chosen = overdue[0]
        elif len(overdue) > 1:
            chosen = min(overdue, key=lambda j: j.fire_at)
        else:
            # Multiple future/pending — pick nearest fire_at.
            chosen = min(linked, key=lambda j: j.fire_at)

    job = reschedule_reminder(
        jobs,
        chosen.id,
        fire_at,
        service=service,
    )
    if job is None:
        return task, None, "Could not reschedule reminder"
    return task, job, None


def result_dicts(
    task: Task | None,
    job: DelayedJob | None = None,
    cancelled: list[DelayedJob] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True}
    if task is not None:
        out["task"] = task.to_dict()
    if job is not None:
        out["job"] = job.to_dict()
    if cancelled is not None:
        out["cancelled_jobs"] = [j.to_dict() for j in cancelled]
    return out
