"""Deterministic store mutations. The LLM never calls this against the DB."""

from __future__ import annotations

from typing import Any

from state.due_utterance_policy import except_keep_from_utterance
from tools import memory_tools, reminder_tools, task_tools
from tools.datetime_convert import format_stored_as_local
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
    result["deleted_count"] = int(result.get("count") or len(cancelled))
    result["deleted_titles"] = [_job_title(j) for j in cancelled]
    result["remaining_reminders"] = _remaining_reminders(list(remaining))
    return result


def _annotate_list(result: dict[str, Any], *, action: str) -> dict[str, Any]:
    result = dict(result)
    result["action"] = action
    jobs = result.get("jobs") or []
    result["remaining_reminders"] = _remaining_reminders(list(jobs))
    return result


def execute_store_plan(
    *,
    intent: str,
    keep_title: str | None = None,
    query: str | None = None,
    user_text: str,
) -> dict[str, Any]:
    """Validate extractor JSON against the live store, then mutate."""
    if intent == "list_reminders":
        return _annotate_list(reminder_tools.reminders_list(), action=intent)

    if intent == "delete_reminders_except":
        keep = except_keep_from_utterance(user_text) or (
            keep_title or ""
        ).strip()
        if not keep:
            listed = reminder_tools.reminders_list()
            return {
                "ok": False,
                "action": intent,
                "code": "keep_not_found",
                "error": "Need a reminder title to keep — nothing was cancelled",
                "deleted_count": 0,
                "deleted_titles": [],
                "cancelled_jobs": [],
                "remaining": listed.get("jobs") or [],
                "remaining_reminders": _remaining_reminders(
                    list(listed.get("jobs") or [])
                ),
            }
        return _annotate_cancel(
            reminder_tools.reminders_cancel(except_contains=keep),
            action=intent,
        )

    if intent == "delete_reminders":
        keep = except_keep_from_utterance(user_text)
        if keep:
            return _annotate_cancel(
                reminder_tools.reminders_cancel(except_contains=keep),
                action="delete_reminders_except",
            )
        return _annotate_cancel(
            reminder_tools.reminders_cancel(all_pending=True),
            action=intent,
        )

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
