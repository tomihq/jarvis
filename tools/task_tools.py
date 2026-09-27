"""Agent-facing tools over TaskStore. The store is Jarvis-owned.

Natural-language understanding stays here / in the model — TaskStore only
does structural filters (id, status, casefold substring).

Relative due times are computed here from the host clock so the model
does not invent dates.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from state.models import ResolveResult, Task, TaskStatus
from state.task_store import TaskStore

_tasks: TaskStore | None = None
_default_source: str = "general"

_TIME_RE = re.compile(
    r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$"
)

# Optional day prefix before a clock: "tomorrow 09:00", "+1 09:00"
_DAY_PREFIX_RE = re.compile(
    r"^(?:"
    r"(tomorrow|mañana|manana)\s+|"
    r"\+(\d+)\s+"
    r")",
    re.IGNORECASE,
)

_AMPM_RE = re.compile(
    r"\s*(a\.?m\.?|p\.?m\.?)\s*$",
    re.IGNORECASE,
)


def resolve_due(
    *,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    due_day_offset: int | None = None,
    now: datetime | None = None,
) -> tuple[str | None, dict | None]:
    """Compute an ISO due timestamp from absolute or relative inputs.

    ``due_at_local`` is a local clock (HH:MM). Optional day shift via
    ``due_day_offset`` (1 = tomorrow) or a prefix in the string
    (``tomorrow 09:00``, ``mañana 09:00``, ``+1 09:00``).

    If the resolved local clock is still in the past, it rolls forward
    one day at a time until it is strictly after ``now`` — so
    ``due_at_local="09:00"`` said at 19:00 becomes tomorrow 09:00,
    not an immediate overdue fire.

    Returns (due_iso, error_dict). error_dict is set on failure.
    """
    provided = [
        x is not None and x != ""
        for x in (due, due_in_minutes, due_at_local)
    ]
    if sum(provided) > 1:
        return None, {
            "ok": False,
            "error": (
                "Provide only one of due, due_in_minutes, due_at_local"
            ),
        }

    if due_day_offset is not None and due_at_local is None:
        return None, {
            "ok": False,
            "error": "due_day_offset requires due_at_local",
        }

    clock = now or datetime.now().astimezone()

    if due_in_minutes is not None:
        try:
            minutes = int(due_in_minutes)
        except (TypeError, ValueError):
            return None, {
                "ok": False,
                "error": "due_in_minutes must be an integer",
            }
        stamp = clock + timedelta(minutes=minutes)
        return stamp.isoformat(), None

    if due_at_local is not None:
        stamp, err = _resolve_due_at_local(
            due_at_local,
            clock=clock,
            day_offset=due_day_offset,
        )
        if err is not None:
            return None, err
        return stamp.isoformat(), None

    if due is not None and str(due).strip():
        return str(due).strip(), None

    return None, None


def _resolve_due_at_local(
    due_at_local: str,
    *,
    clock: datetime,
    day_offset: int | None,
) -> tuple[datetime | None, dict | None]:
    raw = due_at_local.strip()
    offset = int(day_offset or 0)

    prefix = _DAY_PREFIX_RE.match(raw)
    if prefix:
        if prefix.group(1):
            offset += 1
        elif prefix.group(2):
            offset += int(prefix.group(2))
        raw = raw[prefix.end() :].strip()

    if offset < 0:
        return None, {
            "ok": False,
            "error": "due_day_offset must be >= 0",
        }

    lower = raw.lower().replace(".", "")
    ampm = _AMPM_RE.search(lower)
    is_pm = False
    is_am = False
    if ampm:
        token = ampm.group(1).lower().replace(".", "")
        is_pm = token.startswith("p")
        is_am = token.startswith("a")
        lower = lower[: ampm.start()].strip()

    # Accept "19" → 19:00
    if re.fullmatch(r"\d{1,2}", lower):
        lower = f"{lower}:00"
    match = _TIME_RE.match(lower)
    if not match:
        return None, {
            "ok": False,
            "error": (
                "due_at_local must look like HH:MM "
                f"(got {due_at_local!r})"
            ),
        }
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or 0)
    if is_pm and hour < 12:
        hour += 12
    elif is_am and hour == 12:
        hour = 0
    if hour > 23 or minute > 59 or second > 59:
        return None, {
            "ok": False,
            "error": f"Invalid clock time: {due_at_local!r}",
        }

    stamp = clock.replace(
        hour=hour,
        minute=minute,
        second=second,
        microsecond=0,
    ) + timedelta(days=offset)

    # Never schedule a local-clock reminder in the past — roll forward.
    while stamp <= clock:
        stamp += timedelta(days=1)

    return stamp, None


def bind(tasks: TaskStore, source: str = "general") -> None:
    global _tasks, _default_source
    _tasks = tasks
    _default_source = source


def _store() -> TaskStore:
    if _tasks is None:
        raise RuntimeError("Task store is not bound")
    return _tasks


def current_time() -> dict:
    """
    Return the host's current local datetime.

    Use when the user asks what time it is, or before answering relative
    time questions ("in an hour", "what time will that be?"). Prefer
    tasks_create_with_reminder(due_in_minutes=...) for dated tasks —
    that tool already uses this clock.

    Returns:
        iso, timezone, unix.
    """
    now = datetime.now().astimezone()
    return {
        "iso": now.isoformat(),
        "timezone": str(now.tzinfo),
        "unix": int(now.timestamp()),
    }


def _status_filter(status: str) -> tuple[TaskStatus | None, dict | None]:
    status_norm = status.strip().lower()
    if status_norm == "all":
        return None, None
    allowed = {"open", "done", "cancelled"}
    if status_norm not in allowed:
        return None, {
            "ok": False,
            "error": f"status must be one of {sorted(allowed)} or all",
        }
    return status_norm, None  # type: ignore[return-value]


def _from_matches(matches: list[Task]) -> ResolveResult:
    if not matches:
        return ResolveResult(status="none")
    if len(matches) == 1:
        return ResolveResult(status="matched", task=matches[0])
    return ResolveResult(status="ambiguous", candidates=matches[:5])


def tasks_create(
    title: str,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    tags: str | None = None,
) -> dict:
    """
    Create one open task with no deadline.

    Prefer this when the user declined a deadline or clearly wants an
    undated note. If a deadline is known, call tasks_create_with_reminder
    instead — every Task with a due must have a reminder. If this tool
    is called with a due anyway, a reminder is created automatically
    when the job store is bound.

    Args:
        title: Short task title.
        due: Optional absolute ISO date/datetime (implies reminder).
        due_in_minutes: Optional offset from now (implies reminder).
        due_at_local: Optional local clock time today as HH:MM
            (implies reminder).
        tags: Optional comma-separated tags.
    """
    due_iso, err = resolve_due(
        due=due,
        due_in_minutes=due_in_minutes,
        due_at_local=due_at_local,
    )
    if err is not None:
        return err

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]

    # Invariant: deadline ⇒ reminder. Prefer the dedicated tool, but if
    # the model passes a due here, still pair Task + DelayedJob.
    if due_iso is not None:
        from tools import reminder_tools

        jobs = getattr(reminder_tools, "_jobs", None)
        if jobs is not None:
            return reminder_tools.tasks_create_with_reminder(
                title=title,
                message=title,
                due=due_iso,
                tags=tags,
            )

    task = _store().create(
        title,
        due=due_iso,
        tags=tag_list,
        source=_default_source,
    )
    return {"ok": True, "task": task.to_dict()}


def tasks_create_many(
    titles: str,
    tags: str | None = None,
) -> dict:
    """
    Create several open tasks from a newline- or semicolon-separated list.

    Use when all tasks share the same timing needs (or none). If each item
    has a different due, call tasks_create once per item instead.

    Args:
        titles: Titles separated by newlines or semicolons.
        tags: Optional comma-separated tags applied to every task.
    """
    parts: list[str] = []
    for chunk in titles.replace(";", "\n").splitlines():
        chunk = chunk.strip()
        if chunk:
            parts.append(chunk)

    if not parts:
        return {"ok": False, "error": "No titles provided"}

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    created = _store().create_many(
        parts,
        tags=tag_list,
        source=_default_source,
    )
    return {
        "ok": True,
        "count": len(created),
        "tasks": [t.to_dict() for t in created],
    }


def tasks_list(status: str = "open") -> dict:
    """
    List tasks by status.

    Args:
        status: open, done, cancelled, or all.
    """
    filter_status, err = _status_filter(status)
    if err is not None:
        return err

    tasks = _store().list(status=filter_status)
    return {
        "ok": True,
        "count": len(tasks),
        "tasks": [t.to_dict() for t in tasks],
    }


def tasks_resolve(
    title_contains: str,
    status: str = "open",
) -> dict:
    """
    Find tasks whose title/tags contain a distinctive substring.

    Pass a fragment from the real title (e.g. "Álgebra Lineal #1"), not a
    full spoken sentence. For "the last X", list open tasks and choose the
    newest id yourself — the store does not interpret language.

    Returns matched | ambiguous | none. If ambiguous, ask which candidate.

    Args:
        title_contains: Case-insensitive substring to look for.
        status: Filter pool (default open). Use all for any status.
    """
    filter_status, err = _status_filter(status)
    if err is not None:
        return err

    matches = _store().find(
        title_contains=title_contains,
        status=filter_status,
    )
    result = _from_matches(matches)
    return {"ok": True, **result.to_dict()}


def tasks_complete(
    task_id: str | None = None,
    title_contains: str | None = None,
) -> dict:
    """
    Mark a task done by id, or by a distinctive title substring.

    Prefer task_id when known. If title_contains matches several tasks,
    do not guess — return candidates so you can ask the user.

    Also cancels any pending reminders linked to that task.

    Args:
        task_id: Exact task id when known.
        title_contains: Substring from the task title when id is unknown.
    """
    store = _store()

    if task_id:
        return _complete_with_reminders(task_id)

    if not title_contains:
        return {
            "ok": False,
            "error": "Provide task_id or title_contains",
        }

    resolved = _from_matches(
        store.find(title_contains=title_contains, status="open")
    )
    if resolved.status == "matched" and resolved.task is not None:
        return _complete_with_reminders(resolved.task.id)

    if resolved.status == "ambiguous":
        return {
            "ok": False,
            "error": "ambiguous",
            "candidates": [t.to_dict() for t in resolved.candidates],
        }

    return {"ok": False, "error": "No matching open task"}


def _complete_with_reminders(task_id: str) -> dict:
    """Complete task and cancel linked reminders via use-case when bound."""
    from state import task_reminder_use_cases as use_cases
    from tools import reminder_tools

    jobs = getattr(reminder_tools, "_jobs", None)
    service = getattr(reminder_tools, "_service", None)
    if jobs is not None:
        task, cancelled = use_cases.complete_task_and_cancel_reminder(
            _store(),
            jobs,
            task_id,
            service=service,
        )
        if task is None:
            return {"ok": False, "error": f"Unknown task id: {task_id}"}
        return use_cases.result_dicts(task, cancelled=cancelled)

    task = _store().complete(task_id)
    if task is None:
        return {"ok": False, "error": f"Unknown task id: {task_id}"}
    return {"ok": True, "task": task.to_dict()}
