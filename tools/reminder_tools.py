"""Agent-facing reminder tools. LLM never touches DelayedJobStore directly.

Task+reminder pairs go through create_task_with_reminder (logical atomicity).
Completion goes through complete_task_and_cancel_reminder.
"""

from __future__ import annotations

from scheduling.delayed_job_service import DelayedJobService
from state.delayed_job_store import DelayedJobStore
from state import task_reminder_use_cases as use_cases
from state.task_store import TaskStore
from tools.task_tools import resolve_due

_jobs: DelayedJobStore | None = None
_tasks: TaskStore | None = None
_service: DelayedJobService | None = None
_default_source: str = "general"


def bind(
    jobs: DelayedJobStore,
    tasks: TaskStore,
    service: DelayedJobService | None = None,
    source: str = "general",
) -> None:
    global _jobs, _tasks, _service, _default_source
    _jobs = jobs
    _tasks = tasks
    _service = service
    _default_source = source


def _job_store() -> DelayedJobStore:
    if _jobs is None:
        raise RuntimeError("Delayed job store is not bound")
    return _jobs


def _task_store() -> TaskStore:
    if _tasks is None:
        raise RuntimeError("Task store is not bound")
    return _tasks


def tasks_create_with_reminder(
    title: str,
    message: str | None = None,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    tags: str | None = None,
) -> dict:
    """
    Create one open task AND a reminder that fires at the given time.

    Use when the user asks to be reminded about a task (e.g. "avisame a
    las 19 que tengo que salir a correr"). Do NOT call tasks_create and
    reminders_create separately for that case — this tool is the single
    logical operation.

    Args:
        title: Short task title.
        message: Reminder text spoken later. Same language as the user.
            Defaults to the title.
        due: Optional absolute ISO datetime for the reminder.
        due_in_minutes: Optional offset from now.
        due_at_local: Optional local clock time today as HH:MM.
        tags: Optional comma-separated tags.
    """
    fire_at, err = resolve_due(
        due=due,
        due_in_minutes=due_in_minutes,
        due_at_local=due_at_local,
    )
    if err is not None:
        return err
    if not fire_at:
        return {
            "ok": False,
            "error": (
                "Provide due, due_in_minutes, or due_at_local "
                "for the reminder"
            ),
        }

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    reminder_text = (message or title).strip()
    task, job = use_cases.create_task_with_reminder(
        _task_store(),
        _job_store(),
        title=title,
        message=reminder_text,
        fire_at=fire_at,
        tags=tag_list,
        source=_default_source,
        service=_service,
    )
    print(
        f"[reminder] SCHEDULED id={job.id[:8]} "
        f"fire_at={job.fire_at} task={task.id[:8]} "
        f"msg={reminder_text[:48]!r}"
    )
    return use_cases.result_dicts(task, job)


def reminders_create(
    message: str,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    task_id: str | None = None,
) -> dict:
    """
    Schedule a reminder without creating a new task.

    Prefer tasks_create_with_reminder when the user also has a to-do.
    Use this only for a standalone nudge (no new Task), or when linking
    to an existing task_id.

    Args:
        message: Text to deliver when the reminder fires. Use the same
            language as the user's request.
        due: Optional absolute ISO datetime.
        due_in_minutes: Optional offset from now.
        due_at_local: Optional local clock time today as HH:MM.
        task_id: Optional existing task to link (cancelled if task completes).
    """
    fire_at, err = resolve_due(
        due=due,
        due_in_minutes=due_in_minutes,
        due_at_local=due_at_local,
    )
    if err is not None:
        return err
    if not fire_at:
        return {
            "ok": False,
            "error": (
                "Provide due, due_in_minutes, or due_at_local"
            ),
        }
    if not (message or "").strip():
        return {"ok": False, "error": "message is required"}

    job = use_cases.create_reminder_only(
        _job_store(),
        message=message.strip(),
        fire_at=fire_at,
        task_id=task_id,
        service=_service,
    )
    print(
        f"[reminder] SCHEDULED id={job.id[:8]} "
        f"fire_at={job.fire_at} "
        f"task={job.task_id[:8] if job.task_id else '-'} "
        f"msg={message.strip()[:48]!r}"
    )
    return use_cases.result_dicts(None, job)


def reminders_list() -> dict:
    """List pending delayed jobs (reminders)."""
    pending = _job_store().list_pending()
    return {
        "ok": True,
        "count": len(pending),
        "jobs": [j.to_dict() for j in pending],
    }


def cancel_for_task(task_id: str) -> list:
    """Cancel pending reminders for a task. Used by complete use-case."""
    if _service is not None:
        return _service.cancel_for_task(task_id)
    return _job_store().cancel_for_task(task_id)
