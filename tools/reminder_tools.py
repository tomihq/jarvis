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

    Required whenever a Task has a deadline (user need not say
    "avisame" / "remind me"). Deadline time = reminder fire time.
    Do NOT call tasks_create with a due, and do NOT call tasks_create
    + reminders_create separately — this tool is the single logical
    operation.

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


def reminders_cancel(
    job_id: str | None = None,
    message_contains: str | None = None,
    all_pending: bool = False,
) -> dict:
    """
    Cancel pending reminder(s).

    Use when the user asks to delete / cancel / clear reminders.
    Prefer job_id from reminders_list. For "cancel all reminders",
    pass all_pending=True.

    Args:
        job_id: Exact delayed-job id when known.
        message_contains: Substring of the reminder message to match.
        all_pending: If true, cancel every pending reminder.
    """
    store = _job_store()
    service = _service

    if all_pending:
        pending = list(store.list_pending())
        cancelled = []
        for job in pending:
            if service is not None:
                service.cancel(job.id)
            else:
                store.cancel(job.id)
            cancelled.append(store.get(job.id) or job)
        print(
            f"[reminder] CANCEL all — {len(cancelled)} job(s)"
        )
        return {
            "ok": True,
            "count": len(cancelled),
            "cancelled_jobs": [
                j.to_dict() for j in cancelled if j is not None
            ],
        }

    if job_id:
        before = store.get(job_id)
        if before is None:
            return {"ok": False, "error": f"Unknown job id: {job_id}"}
        if before.status != "pending":
            return {
                "ok": False,
                "error": f"Job is not pending (status={before.status})",
                "job": before.to_dict(),
            }
        if service is not None:
            job = service.cancel(job_id)
        else:
            job = store.cancel(job_id)
        return {
            "ok": True,
            "count": 1 if job else 0,
            "cancelled_jobs": [job.to_dict()] if job else [],
        }

    if not message_contains or not str(message_contains).strip():
        return {
            "ok": False,
            "error": "Provide job_id, message_contains, or all_pending=True",
        }

    needle = message_contains.casefold().strip()
    matches = [
        j
        for j in store.list_pending()
        if needle in str(j.payload.get("message") or "").casefold()
    ]
    if not matches:
        return {"ok": False, "error": "No matching pending reminder"}
    if len(matches) > 1:
        return {
            "ok": False,
            "error": "ambiguous",
            "candidates": [j.to_dict() for j in matches[:5]],
        }

    job = matches[0]
    if service is not None:
        cancelled = service.cancel(job.id)
    else:
        cancelled = store.cancel(job.id)
    return {
        "ok": True,
        "count": 1 if cancelled else 0,
        "cancelled_jobs": (
            [cancelled.to_dict()] if cancelled else []
        ),
    }


def cancel_for_task(task_id: str) -> list:
    """Cancel pending reminders for a task. Used by complete use-case."""
    if _service is not None:
        return _service.cancel_for_task(task_id)
    return _job_store().cancel_for_task(task_id)


def tasks_reschedule_reminder(
    task_id: str | None = None,
    title_contains: str | None = None,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
) -> dict:
    """
    Reschedule the reminder for an open task — same Task, new fire_at.

    Use when the user says "remind me about that tomorrow" / "pasalo a
    las 10" about an existing to-do (including overdue intentions).
    Do NOT create a second task.

    Args:
        task_id: Exact task id when known.
        title_contains: Distinctive title substring when id is unknown.
        due: Optional absolute ISO datetime.
        due_in_minutes: Optional offset from now.
        due_at_local: Optional local clock time today as HH:MM.
    """
    from tools.task_tools import _from_matches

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

    tasks = _task_store()
    resolved_id = task_id
    if not resolved_id:
        if not title_contains:
            return {
                "ok": False,
                "error": "Provide task_id or title_contains",
            }
        resolved = _from_matches(
            tasks.find(title_contains=title_contains, status="open")
        )
        if resolved.status == "ambiguous":
            return {
                "ok": False,
                "error": "ambiguous",
                "candidates": [
                    t.to_dict() for t in resolved.candidates
                ],
            }
        if resolved.status != "matched" or resolved.task is None:
            return {"ok": False, "error": "No matching open task"}
        resolved_id = resolved.task.id

    task, job, error = use_cases.reschedule_task_reminder(
        tasks,
        _job_store(),
        resolved_id,
        fire_at,
        service=_service,
    )
    if error:
        return {
            "ok": False,
            "error": error,
            "task": task.to_dict() if task else None,
        }

    assert job is not None
    print(
        f"[reminder] RESCHEDULE id={job.id[:8]} "
        f"task={resolved_id[:8]} fire_at={job.fire_at}"
    )
    return use_cases.result_dicts(task, job)


def reminders_reschedule(
    job_id: str,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
) -> dict:
    """
    Reschedule a reminder by job id (same job, new fire_at).

    Prefer tasks_reschedule_reminder when the user names a task.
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
    job = use_cases.reschedule_reminder(
        _job_store(),
        job_id,
        fire_at,
        service=_service,
    )
    if job is None:
        return {
            "ok": False,
            "error": (
                f"Cannot reschedule job {job_id} "
                "(missing or cancelled)"
            ),
        }
    print(
        f"[reminder] RESCHEDULE id={job.id[:8]} "
        f"fire_at={job.fire_at}"
    )
    return use_cases.result_dicts(None, job)
