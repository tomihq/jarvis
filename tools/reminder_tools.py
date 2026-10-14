"""Agent-facing reminder tools. LLM never touches DelayedJobStore directly.

Task+reminder pairs go through create_task_with_reminder (logical atomicity).
Completion goes through complete_task_and_cancel_reminder.
"""

from __future__ import annotations

from typing import Literal

from scheduling.delayed_job_service import DelayedJobService
from state.delayed_job_store import DelayedJobStore
from state.due_utterance_policy import except_keep_from_utterance
from state import task_reminder_use_cases as use_cases
from state.task_store import TaskStore
from tools.task_tools import resolve_due
from tools.turn_context import turn_user_text

DueType = Literal["absolute", "relative"]
RelativeUnit = Literal[
    "seconds",
    "minutes",
    "hours",
    "days",
    "weeks",
    "months",
    "years",
]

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


_PROPOSE_NUDGE = (
    "Dated creates require propose → confirm. "
    "Call tasks_propose_deadline (or reminders_propose) with "
    "due_type absolute|relative and the matching fields, ask the "
    "user, then tasks_confirm_pending. Do not create directly."
)


def tasks_create_with_reminder(
    title: str,
    message: str | None = None,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    tags: str | None = None,
) -> dict:
    """Blocked for agents — use tasks_propose_deadline + confirm."""
    _ = (title, message, due, due_in_minutes, due_at_local, tags)
    return {"ok": False, "error": _PROPOSE_NUDGE}


def reminders_create(
    message: str,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    task_id: str | None = None,
) -> dict:
    """Blocked for agents — use reminders_propose + confirm."""
    _ = (message, due, due_in_minutes, due_at_local, task_id)
    return {"ok": False, "error": _PROPOSE_NUDGE}


def reminders_propose(
    message: str,
    due_type: DueType,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: RelativeUnit | None = None,
    task_id: str | None = None,
) -> dict:
    """
    Propose a standalone reminder for confirmation. Does NOT create.

    IMPORTANT: Optional does NOT mean "fill with a default value".
    Do not send irrelevant optional fields. Omit them entirely.

    ABSOLUTE example: due_type="absolute", local_datetime="2026-09-29T09:00:00"
    (omit relative_amount, relative_unit).

    RELATIVE example: due_type="relative", relative_amount=10,
    relative_unit="minutes" (omit local_datetime).

    Args:
        message: Text to deliver when the reminder fires.
        due_type: Discriminator. Must be "absolute" or "relative".
        local_datetime: ONLY when due_type="absolute". Naive local ISO.
            When due_type="relative", OMIT this field entirely.
        relative_amount: ONLY when due_type="relative". Positive integer.
            When due_type="absolute", OMIT entirely. Do NOT send 0.
        relative_unit: ONLY when due_type="relative". When
            due_type="absolute", OMIT entirely. Do NOT send "minutes"
            as a placeholder.
        task_id: Optional existing task to link. OMIT if unused.
    """
    from tools import task_tools

    return task_tools.reminders_propose(
        message=message,
        due_type=due_type,
        local_datetime=local_datetime,
        relative_amount=relative_amount,
        relative_unit=relative_unit,
        task_id=task_id,
    )


def _job_title(job) -> str:
    tasks = _task_store()
    tasks.reload()
    if job.task_id:
        task = tasks.get(job.task_id)
        if task is not None and (task.title or "").strip():
            return task.title.strip()
    payload = job.payload if isinstance(job.payload, dict) else {}
    return str(payload.get("message") or "").strip()


def _job_haystack(job) -> str:
    payload = job.payload if isinstance(job.payload, dict) else {}
    parts = [
        _job_title(job),
        str(payload.get("message") or ""),
    ]
    return " ".join(parts).casefold()


def _job_out(job) -> dict:
    from tools.datetime_convert import format_stored_as_local
    from tools.task_tools import user_timezone

    row = job.to_dict()
    row["title"] = _job_title(job)
    # fire_at is UTC; give the model the user-local label so it never
    # reads "20:30Z" as "today at 20:30".
    row["local_label"] = format_stored_as_local(
        str(row.get("fire_at") or ""), user_timezone()
    )
    return row


def _remaining_jobs() -> list[dict]:
    return [_job_out(j) for j in _job_store().list_pending()]


_INVALID_LOCAL_DATE = (
    "local_date must be YYYY-MM-DD (the calendar day in the user's "
    "timezone), or be omitted to list everything."
)


def _filter_jobs_by_day(jobs: list[dict], local_date: str | None):
    """(jobs, day, error) — host filters by timestamp; the model names the day."""
    from tools.datetime_convert import parse_local_date, stored_in_local_day
    from tools.task_tools import user_timezone

    if local_date is None or not str(local_date).strip():
        return jobs, None, None
    day = parse_local_date(local_date)
    if day is None:
        return jobs, None, {"ok": False, "error": _INVALID_LOCAL_DATE}
    tz = user_timezone()
    kept = [
        j for j in jobs
        if stored_in_local_day(str(j.get("fire_at") or ""), day, tz)
    ]
    return kept, day, None


def _cancel_jobs(jobs: list) -> list:
    store = _job_store()
    service = _service
    cancelled = []
    for job in jobs:
        if service is not None:
            service.cancel(job.id)
        else:
            store.cancel(job.id)
        cancelled.append(store.get(job.id) or job)
    return cancelled


def reminders_list(local_date: str | None = None) -> dict:
    """List pending reminders, optionally only those due on one day.

    Each job carries `local_label` (user-local datetime) — speak that,
    never the UTC `fire_at`.

    Args:
        local_date: Calendar day in the user's timezone as YYYY-MM-DD
            when the user scopes the question to a day ("today",
            "tomorrow", "on the 20th"). Take the date from the
            "Current datetime" lines. OMIT to list everything.
    """
    from tools.datetime_convert import format_day_label
    from tools.task_tools import user_timezone

    jobs_out, day, err = _filter_jobs_by_day(_remaining_jobs(), local_date)
    if err is not None:
        return err
    out: dict = {
        "ok": True,
        "count": len(jobs_out),
        "jobs": jobs_out,
    }
    if day is not None:
        out["local_date"] = day.isoformat()
        out["day_label"] = format_day_label(day, user_timezone())
    return out


def preview_cancel(
    *,
    job_id: str | None = None,
    job_ids: str | None = None,
    message_contains: str | None = None,
    all_pending: bool = False,
    except_contains: str | None = None,
    keep_contains: str | None = None,
    keep_today: bool = False,
) -> dict:
    """Resolve which pending reminders would be cancelled. Does not mutate."""
    from tools.datetime_convert import (
        get_current_datetime_payload,
        parse_local_date,
        stored_in_local_day,
    )
    from tools.task_tools import user_timezone

    store = _job_store()
    pending = list(store.list_pending())
    keep_needle = (
        (except_contains or keep_contains or "").strip()
        or except_keep_from_utterance(turn_user_text())
    )
    if keep_today:
        keep_needle = None

    if keep_today:
        clock = get_current_datetime_payload(user_timezone())
        day = parse_local_date(str(clock.get("local") or "")[:10])
        tz = user_timezone()
        if day is None:
            return {
                "ok": False,
                "error": "Could not resolve today's date",
                "code": "keep_not_found",
                "targets": [],
                "keepers": [],
            }
        keepers = [
            j for j in pending
            if stored_in_local_day(str(j.fire_at or ""), day, tz)
        ]
        targets = [j for j in pending if j not in keepers]
        return {"ok": True, "targets": targets, "keepers": keepers}

    if keep_needle:
        keep_cf = keep_needle.casefold()
        keepers = [j for j in pending if keep_cf in _job_haystack(j)]
        if not keepers:
            return {
                "ok": False,
                "error": (
                    f"except {keep_needle!r} matched no pending reminder "
                    "— nothing was cancelled"
                ),
                "code": "except_not_found",
                "targets": [],
                "keepers": [],
            }
        targets = [j for j in pending if keep_cf not in _job_haystack(j)]
        return {"ok": True, "targets": targets, "keepers": keepers}

    if all_pending:
        return {"ok": True, "targets": pending, "keepers": []}

    if job_id:
        before = store.get(job_id)
        if before is None:
            return {
                "ok": False,
                "error": f"Unknown job id: {job_id}",
                "code": "not_found",
                "targets": [],
                "keepers": [],
            }
        if before.status != "pending":
            return {
                "ok": False,
                "error": f"Job is not pending (status={before.status})",
                "code": "not_pending",
                "job": before.to_dict(),
                "targets": [],
                "keepers": [],
            }
        return {"ok": True, "targets": [before], "keepers": []}

    ids = [
        part.strip()
        for part in str(job_ids or "").split(",")
        if part.strip()
    ]
    if ids:
        by_id = {j.id: j for j in pending}
        targets = []
        missing = []
        for item in ids:
            job = by_id.get(item)
            if job is None:
                missing.append(item)
            else:
                targets.append(job)
        if missing and not targets:
            return {
                "ok": False,
                "error": f"Unknown job id: {missing[0]}",
                "code": "not_found",
                "targets": [],
                "keepers": [],
            }
        return {"ok": True, "targets": targets, "keepers": []}

    if not message_contains or not str(message_contains).strip():
        return {
            "ok": False,
            "error": (
                "Provide job_id, job_ids, message_contains, or all_pending=True"
            ),
            "targets": [],
            "keepers": [],
        }

    needle = message_contains.casefold().strip()
    matches = [j for j in pending if needle in _job_haystack(j)]
    if not matches:
        return {
            "ok": False,
            "error": "No matching pending reminder",
            "code": "not_found",
            "targets": [],
            "keepers": [],
        }
    if len(matches) > 1:
        return {
            "ok": False,
            "error": "ambiguous",
            "code": "ambiguous",
            "candidates": [_job_out(j) for j in matches[:5]],
            "targets": [],
            "keepers": [],
        }
    return {"ok": True, "targets": matches, "keepers": []}


def apply_cancel_ids(job_ids: list[str]) -> dict:
    """Cancel these exact pending job ids. Used only by confirm."""
    store = _job_store()
    pending = {j.id: j for j in store.list_pending()}
    targets = [pending[i] for i in job_ids if i in pending]
    cancelled = _cancel_jobs(targets)
    remaining = _remaining_jobs()
    print(f"[reminder] CANCEL frozen {len(cancelled)} job(s)")
    return {
        "ok": True,
        "count": len(cancelled),
        "cancelled_jobs": [_job_out(j) for j in cancelled if j is not None],
        "remaining": remaining,
        "deleted_titles": [
            _job_title(j) for j in cancelled if j is not None
        ],
    }


def reminders_cancel(
    job_id: str | None = None,
    job_ids: str | None = None,
    message_contains: str | None = None,
    all_pending: bool = False,
    except_contains: str | None = None,
    keep_contains: str | None = None,
    keep_today: bool = False,
) -> dict:
    """
    Propose cancelling pending reminder(s). Confirm to apply.

    Prefer job_id / job_ids from reminders_list. For "cancel all reminders",
    pass all_pending=True. For "remove all except X", pass except_contains
    (or keep_contains) or rely on the host parsing "except X" from the
    user utterance. Does not mutate until tasks_confirm_pending.

    Args:
        job_id: Exact delayed-job id when known.
        job_ids: Comma-separated delayed-job ids for batch cancel.
        message_contains: Substring of title or message to match.
        all_pending: If true, target every pending reminder (minus except).
        except_contains: Keep jobs whose title/message contain this text.
        keep_contains: Alias of except_contains.
        keep_today: Keep jobs firing today in the user timezone.
    """
    from state.store_intent_policy import except_keep_is_today, store_domain_from_utterance
    from tools import task_tools

    domain = store_domain_from_utterance(turn_user_text())
    if domain == "tasks":
        return {
            "ok": False,
            "error": (
                "The user asked about tasks, not reminders. "
                "Call tasks_cancel instead."
            ),
            "code": "wrong_store",
            "cancelled_jobs": [],
            "remaining": _remaining_jobs(),
        }

    if except_keep_is_today(turn_user_text()):
        keep_today = True

    preview = preview_cancel(
        job_id=job_id,
        job_ids=job_ids,
        message_contains=message_contains,
        all_pending=all_pending,
        except_contains=except_contains,
        keep_contains=keep_contains,
        keep_today=keep_today,
    )
    if preview.get("ok") is not True:
        out = dict(preview)
        out.setdefault("cancelled_jobs", [])
        out.setdefault("remaining", _remaining_jobs())
        return out

    targets = list(preview.get("targets") or [])
    keepers = list(preview.get("keepers") or [])
    if not targets:
        remaining = _remaining_jobs()
        if not remaining:
            return {
                "ok": True,
                "count": 0,
                "proposed": False,
                "cancelled_jobs": [],
                "remaining": [],
                "message": "You don't have any pending reminders.",
            }
        return {
            "ok": True,
            "count": 0,
            "proposed": False,
            "cancelled_jobs": [],
            "remaining": remaining,
            "message": "Nothing to remove — those reminders stay.",
        }

    titles = [_job_title(j) for j in targets]
    keep_titles = [_job_title(j) for j in keepers]
    from state.confirm_resolution import mutation_ask

    ask = mutation_ask(noun="reminders", targets=titles, keepers=keep_titles)
    return task_tools.propose_store_mutation(
        kind="delete_reminders",
        args={
            "kind": "delete_reminders",
            "job_ids": [j.id for j in targets],
            "titles": titles,
            "keep_titles": keep_titles,
        },
        ask=ask,
        extra={"titles": titles, "keep_titles": keep_titles},
    )


def apply_reschedule(
    *,
    task_id: str | None,
    job_id: str | None,
    fire_at: str,
) -> dict:
    """Apply a frozen reschedule. Used only by confirm."""
    if not fire_at:
        return {"ok": False, "error": "Pending confirmation missing due_utc"}
    if task_id:
        task, job, error = use_cases.reschedule_task_reminder(
            _task_store(),
            _job_store(),
            task_id,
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
        return use_cases.result_dicts(task, job)
    if job_id:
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
        return use_cases.result_dicts(None, job)
    return {"ok": False, "error": "Pending reschedule missing id"}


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
    task = None
    if resolved_id:
        task = tasks.get(resolved_id)
        if task is None:
            return {"ok": False, "error": f"Unknown task id: {resolved_id}"}
    else:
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
        task = resolved.task
        resolved_id = task.id

    from tools.datetime_convert import format_stored_as_local
    from tools.task_tools import propose_store_mutation, user_timezone

    title = task.title if task is not None else "that"
    label = format_stored_as_local(fire_at, user_timezone()) or fire_at
    ask = (
        f'I\'ll move "{title}" to {label} your local time. '
        "Is that correct?"
    )
    return propose_store_mutation(
        kind="reschedule_reminder",
        args={
            "kind": "reschedule_reminder",
            "task_id": resolved_id,
            "due_utc": fire_at,
            "title": title,
        },
        ask=ask,
        extra={"title": title, "local_label": label, "due_utc": fire_at},
    )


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
    existing = _job_store().get(job_id)
    if existing is None:
        return {
            "ok": False,
            "error": (
                f"Cannot reschedule job {job_id} "
                "(missing or cancelled)"
            ),
        }
    from tools.datetime_convert import format_stored_as_local
    from tools.task_tools import propose_store_mutation, user_timezone

    title = _job_title(existing) or "that"
    label = format_stored_as_local(fire_at, user_timezone()) or fire_at
    ask = (
        f'I\'ll move "{title}" to {label} your local time. '
        "Is that correct?"
    )
    return propose_store_mutation(
        kind="reschedule_reminder",
        args={
            "kind": "reschedule_reminder",
            "job_id": job_id,
            "due_utc": fire_at,
            "title": title,
        },
        ask=ask,
        extra={"title": title, "local_label": label, "due_utc": fire_at},
    )
