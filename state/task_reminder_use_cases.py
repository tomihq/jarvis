"""Logical atomicity for Task + DelayedJob pairs.

TaskStore and DelayedJobStore remain independent (no cross-calls).
These use-cases coordinate both. JSON files have no real cross-file
transaction — create compensates on job failure; complete relies on
cancel_for_task + startup reconcile + pre-trigger Task reads.
"""

from __future__ import annotations

from typing import Any, Protocol

from state.delayed_job_store import DelayedJobStore
from state.models import DelayedJob, Task
from state.task_store import TaskStore


class _Notifyable(Protocol):
    def notify_jobs_changed(self) -> None: ...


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
            payload={"message": message},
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
    job = jobs.create(
        type="reminder",
        fire_at=fire_at,
        payload={"message": message},
        task_id=task_id,
        require_unlocked=require_unlocked,
        require_user_present=require_user_present,
    )
    if service is not None:
        service.notify_jobs_changed()
    return job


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
