"""Deterministic store mutations. The LLM never calls this against the DB."""

from __future__ import annotations

from typing import Any

from tools import memory_tools, reminder_tools, task_tools
from tools.datetime_convert import format_stored_as_local, local_clock_hhmm
from tools.task_tools import user_timezone


def _job_title(job: dict) -> str:
    payload = job.get("payload") or {}
    return str(
        job.get("title") or payload.get("message") or ""
    ).strip()


def _job_date(job: dict) -> str:
    fire_at = str(job.get("fire_at") or "")
    if not fire_at:
        return ""
    try:
        return format_stored_as_local(fire_at, user_timezone()) or fire_at
    except Exception:
        return fire_at


def _remaining_reminders(jobs: list[dict]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for job in jobs:
        title = _job_title(job)
        row = {"title": title}
        when = _job_date(job)
        if when:
            row["date"] = when
        out.append(row)
    return out


def _annotate_cancel(result: dict[str, Any], *, action: str) -> dict[str, Any]:
    cancelled = result.get("cancelled_jobs") or []
    remaining = result.get("remaining")
    if remaining is None:
        remaining = []
    result = dict(result)
    result["action"] = action
    if result.get("proposed") is True:
        result["deleted_count"] = 0
        result["deleted_titles"] = []
        remaining_live = reminder_tools.reminders_list().get("jobs") or []
        result["remaining_reminders"] = _remaining_reminders(list(remaining_live))
        return result
    result["deleted_count"] = int(result.get("count") or len(cancelled))
    result["deleted_titles"] = result.get("deleted_titles") or [
        _job_title(j) for j in cancelled
    ]
    result["remaining_reminders"] = _remaining_reminders(list(remaining))
    return result


def _annotate_list(result: dict[str, Any], *, action: str) -> dict[str, Any]:
    result = dict(result)
    result["action"] = action
    jobs = result.get("jobs") or []
    result["remaining_reminders"] = _remaining_reminders(list(jobs))
    return result


def _sort_key(stored_iso: str) -> str:
    # ISO-8601 UTC strings sort lexicographically; legacy offsets are rare.
    return (stored_iso or "").replace("Z", "+00:00")


def _day_view(*, intent: str, local_date: str) -> dict[str, Any]:
    """One calendar day across both stores: tasks due + reminders firing.

    "What do I have to do today?" is an agenda question. A standalone
    reminder ("prepare to go to college", 17:30) is as much part of the
    day as a task with a due date, so the day view merges them. Reminders
    linked to a task already listed are not repeated.
    """
    tasks_res = task_tools.tasks_list(local_date=local_date)
    if tasks_res.get("ok") is False:
        return {**tasks_res, "action": intent}
    jobs_res = reminder_tools.reminders_list(local_date=local_date)
    if jobs_res.get("ok") is False:
        return {**jobs_res, "action": intent}

    tasks = list(tasks_res.get("tasks") or [])
    task_ids = {str(t.get("id")) for t in tasks}
    jobs = [
        j for j in (jobs_res.get("jobs") or [])
        if str(j.get("task_id") or "") not in task_ids
    ]

    tz = user_timezone()
    items: list[dict[str, str]] = []
    for task in tasks:
        due = str(task.get("due") or "")
        items.append(
            {
                "kind": "task",
                "title": str(task.get("title") or "untitled"),
                "at": due,
                "clock": local_clock_hhmm(due, tz) if due else "",
            }
        )
    for job in jobs:
        fire_at = str(job.get("fire_at") or "")
        items.append(
            {
                "kind": "reminder",
                "title": _job_title(job) or "reminder",
                "at": fire_at,
                "clock": local_clock_hhmm(fire_at, tz) if fire_at else "",
            }
        )
    items.sort(key=lambda row: _sort_key(row["at"]))

    return {
        "ok": True,
        "action": "list_day",
        "requested": intent,
        "local_date": tasks_res.get("local_date") or local_date,
        "day_label": tasks_res.get("day_label") or local_date,
        "count": len(items),
        "items": items,
        "tasks": tasks,
        "jobs": jobs,
        "remaining_reminders": _remaining_reminders(jobs),
    }


def execute_store_plan(
    *,
    intent: str,
    keep_title: str | None = None,
    query: str | None = None,
    local_date: str | None = None,
    user_text: str,
    keep_today: bool = False,
) -> dict[str, Any]:
    """Validate extractor JSON against the live store, then propose mutations."""
    from state.store_intent_policy import overlay_delete_plan

    overlay = overlay_delete_plan(
        intent=intent,
        keep_title=keep_title,
        user_text=user_text,
    )
    intent = overlay.intent
    keep_title = overlay.keep_title
    keep_today = overlay.keep_today or keep_today

    if intent in ("list_reminders", "list_tasks") and local_date:
        return _day_view(intent=intent, local_date=local_date)

    if intent == "list_reminders":
        return _annotate_list(reminder_tools.reminders_list(), action=intent)

    if intent in {"delete_reminders", "delete_reminders_except"}:
        return _annotate_cancel(
            reminder_tools.reminders_cancel(
                all_pending=True,
                except_contains=(keep_title or "").strip() or None,
                keep_today=keep_today,
            ),
            action=intent,
        )

    if intent in {"delete_tasks", "delete_tasks_except"}:
        result = dict(
            task_tools.tasks_cancel(
                all_open=True,
                except_contains=(keep_title or "").strip() or None,
                keep_today=keep_today,
            )
        )
        result["action"] = intent
        if result.get("proposed"):
            result["deleted_count"] = 0
            result["deleted_titles"] = []
        remaining_tasks = result.get("remaining_tasks")
        if remaining_tasks is None:
            listed = task_tools.tasks_list()
            remaining_tasks = listed.get("tasks") or []
            result["remaining_tasks"] = remaining_tasks
        return result

    if intent == "list_tasks":
        result = dict(task_tools.tasks_list())
        result["action"] = intent
        return result

    if intent == "list_memory":
        result = dict(memory_tools.memory_list())
        result["action"] = intent
        return result

    if intent == "recall_memory":
        query = (query or user_text or "").strip()
        result = dict(memory_tools.memory_recall(query))
        result["action"] = intent
        return result

    return {
        "ok": False,
        "action": intent or "unknown",
        "error": "unknown store intent",
    }
