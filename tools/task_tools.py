"""Agent-facing tools over TaskStore. The store is Jarvis-owned.

Natural-language temporal understanding stays in the model. This module
provides a read-only clock, deterministic local→UTC conversion, and
propose / revise / confirm for dated creates.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from state.models import ResolveResult, Task, TaskStatus
from state.session_memory import SessionMemory
from state.task_store import TaskStore
from tools.datetime_convert import (
    DEFAULT_TIMEZONE,
    get_current_datetime_payload,
    local_naive_to_utc_iso,
)

_tasks: TaskStore | None = None
_session: SessionMemory | None = None
_timezone: str = DEFAULT_TIMEZONE
_default_source: str = "general"

# Legacy clock strings for reschedule-only resolve_due (not NL dates).
_TIME_RE = re.compile(
    r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$"
)
_AMPM_RE = re.compile(
    r"\s*(a\.?m\.?|p\.?m\.?)\s*$",
    re.IGNORECASE,
)


def bind(
    tasks: TaskStore,
    source: str = "general",
    *,
    session: SessionMemory | None = None,
    timezone: str | None = None,
) -> None:
    global _tasks, _default_source, _session, _timezone
    _tasks = tasks
    _default_source = source
    if session is not None:
        _session = session
    if timezone is not None and str(timezone).strip():
        _timezone = str(timezone).strip()


def set_timezone(timezone: str | None) -> None:
    global _timezone
    if timezone is not None and str(timezone).strip():
        _timezone = str(timezone).strip()


def _store() -> TaskStore:
    if _tasks is None:
        raise RuntimeError("Task store is not bound")
    return _tasks


def _session_mem() -> SessionMemory:
    if _session is None:
        raise RuntimeError("Session memory is not bound")
    return _session


def user_timezone() -> str:
    return _timezone or DEFAULT_TIMEZONE


def resolve_due(
    *,
    due: str | None = None,
    due_in_minutes: int | None = None,
    due_at_local: str | None = None,
    due_day_offset: int | None = None,
    now: datetime | None = None,
) -> tuple[str | None, dict | None]:
    """Legacy relative/clock helper for reschedule paths only.

    Dated creates must use propose + local_datetime, not this API.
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

    from tools.datetime_convert import resolve_timezone

    clock = now or datetime.now(resolve_timezone(user_timezone()))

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
        stamp, err = _resolve_clock_local(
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


def _resolve_clock_local(
    due_at_local: str,
    *,
    clock: datetime,
    day_offset: int | None,
) -> tuple[datetime | None, dict | None]:
    """Parse HH:MM[/am/pm] only — no tomorrow/weekday/month language."""
    raw = due_at_local.strip()
    offset = int(day_offset or 0)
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
    return stamp, None


def get_current_datetime() -> dict:
    """
    Return the current UTC and configured local datetime.

    Call when relative temporal expressions need a factual now
    (tomorrow, at 9, in two hours). Do not invent now or UTC.

    Returns:
        utc, local, timezone (IANA).
    """
    return get_current_datetime_payload(user_timezone())


def current_time() -> dict:
    """Alias for get_current_datetime (legacy name)."""
    return get_current_datetime()


def _build_pending(
    *,
    kind: str,
    local_datetime: str,
    title: str = "",
    message: str | None = None,
    tags: list[str] | None = None,
    task_id: str | None = None,
) -> tuple[dict[str, Any] | None, dict | None]:
    due_utc, local_label, err = local_naive_to_utc_iso(
        local_datetime,
        user_timezone(),
    )
    if err is not None:
        return None, err
    assert due_utc is not None and local_label is not None
    pending: dict[str, Any] = {
        "kind": kind,
        "title": (title or "").strip(),
        "message": (message or title or "").strip(),
        "local_datetime": local_datetime.strip(),
        "timezone": user_timezone(),
        "due_utc": due_utc,
        "local_label": local_label,
    }
    if tags is not None:
        pending["tags"] = list(tags)
    if task_id is not None:
        pending["task_id"] = task_id
    return pending, None


def _proposal_ask(pending: dict[str, Any]) -> str:
    title = (pending.get("title") or "").strip()
    label = pending.get("local_label") or ""
    if title:
        return (
            f'I\'ll create the reminder for "{title}" on '
            f"{label} your local time. Is that correct?"
        )
    return (
        f"I'll remind you on {label} your local time. Is that correct?"
    )


def _same_confirmation_target(
    active_payload: dict[str, Any],
    new_payload: dict[str, Any],
) -> bool:
    """True when a new propose is really a correction of the active one."""
    if (active_payload.get("kind") or "") != (new_payload.get("kind") or ""):
        return False
    a_title = (active_payload.get("title") or "").casefold().strip()
    n_title = (new_payload.get("title") or "").casefold().strip()
    if a_title and n_title:
        return (
            a_title == n_title
            or a_title in n_title
            or n_title in a_title
        )
    # Standalone reminders: same channel → treat as revise of active.
    if not a_title and not n_title:
        return True
    return False


def _submit_confirmation(
    *,
    kind: str,
    pending: dict[str, Any],
) -> dict:
    from state.action_coordinator import USER_CONFIRMATION

    ask = _proposal_ask(pending)
    pending = dict(pending)
    pending["ask"] = ask
    session = _session_mem()
    active = session.actions.active_for(USER_CONFIRMATION)
    # Correction of the active action must revise — never enqueue a twin.
    if active is not None and _same_confirmation_target(
        active.payload, pending
    ):
        print(
            f"[reminder] propose→revise active id={active.id[:8]} "
            f"(same target; not enqueueing)"
        )
        out = session.actions.revise_active(
            USER_CONFIRMATION,
            payload=pending,
            ask=ask,
        )
        out["revised"] = True
        out["propose_rerouted"] = True
        return out
    return session.actions.submit(
        kind=kind,
        payload=pending,
        ask=ask,
        requires=frozenset({USER_CONFIRMATION}),
    )


def tasks_propose_deadline(
    title: str,
    local_datetime: str,
    message: str | None = None,
    tags: str | None = None,
) -> dict:
    """
    Propose a dated task+reminder for user confirmation. Does NOT create.

    If another confirmation is already active, this proposal is queued and
    will become active only after the current one is confirmed, revised
    until confirmed, or discarded — it will not overwrite the active one.

    Args:
        title: Short task title.
        local_datetime: Naive local YYYY-MM-DDTHH:MM[:SS].
        message: Reminder text spoken later (same language as the user).
        tags: Optional comma-separated tags.
    """
    if not (title or "").strip():
        return {"ok": False, "error": "title is required"}
    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    pending, err = _build_pending(
        kind="task_with_reminder",
        local_datetime=local_datetime,
        title=title.strip(),
        message=message,
        tags=tag_list,
    )
    if err is not None:
        return err
    assert pending is not None
    return _submit_confirmation(kind="task_with_reminder", pending=pending)


def reminders_propose(
    message: str,
    local_datetime: str,
    task_id: str | None = None,
) -> dict:
    """
    Propose a standalone reminder for confirmation. Does NOT create.

    Queued behind any active confirmation (same exclusive resource).

    Args:
        message: Text to deliver when the reminder fires.
        local_datetime: Naive local YYYY-MM-DDTHH:MM[:SS].
        task_id: Optional existing task to link.
    """
    if not (message or "").strip():
        return {"ok": False, "error": "message is required"}
    pending, err = _build_pending(
        kind="reminder",
        local_datetime=local_datetime,
        title="",
        message=message.strip(),
        task_id=task_id,
    )
    if err is not None:
        return err
    assert pending is not None
    return _submit_confirmation(kind="reminder", pending=pending)


def tasks_revise_pending(
    title: str | None = None,
    message: str | None = None,
    local_datetime: str | None = None,
) -> dict:
    """
    Update the *active* pending proposal (correction). Still does NOT create.

    Does not touch queued proposals waiting for confirmation. Pass only
    fields that change.
    """
    from state.action_coordinator import USER_CONFIRMATION

    session = _session_mem()
    current = session.pending_confirmation
    if not current:
        return {"ok": False, "error": "No pending confirmation to revise"}

    kind = current.get("kind") or "task_with_reminder"
    new_title = (
        title.strip()
        if title is not None and str(title).strip()
        else current.get("title") or ""
    )
    new_message = (
        message.strip()
        if message is not None and str(message).strip()
        else current.get("message") or new_title
    )
    new_local = (
        local_datetime.strip()
        if local_datetime is not None and str(local_datetime).strip()
        else current.get("local_datetime") or ""
    )
    if not new_local:
        return {"ok": False, "error": "pending has no local_datetime"}

    pending, err = _build_pending(
        kind=kind,
        local_datetime=new_local,
        title=new_title,
        message=new_message,
        tags=current.get("tags"),
        task_id=current.get("task_id"),
    )
    if err is not None:
        return err
    assert pending is not None
    label_subject = pending["title"] or pending["message"] or "that"
    ask = (
        f'Okay — "{label_subject}" on {pending["local_label"]} '
        f"your local time. Is that correct?"
    )
    pending["ask"] = ask
    return session.actions.revise_active(
        USER_CONFIRMATION,
        payload=pending,
        ask=ask,
    )


def tasks_discard_pending(**_kwargs) -> dict:
    """
    Discard the active confirmation without creating. Promotes the next
    queued confirmation (if any).
    """
    from state.action_coordinator import USER_CONFIRMATION

    if _kwargs:
        print(
            f"[reminder] discard_pending ignoring unexpected kwargs: "
            f"{sorted(_kwargs)}"
        )
    session = _session_mem()
    discarded, nxt, err = session.actions.discard_active(USER_CONFIRMATION)
    if err is not None:
        return err
    assert discarded is not None
    out: dict = {
        "ok": True,
        "discarded": True,
        "action_id": discarded.id,
        "queue_remaining": session.actions.queued_count(),
    }
    if nxt is not None:
        out["next_pending"] = dict(nxt.payload)
        out["next_ask"] = nxt.ask
        out["ask"] = nxt.ask
    return out


def _create_from_pending(pending: dict[str, Any]) -> dict:
    """Persist the frozen pending payload. Does not touch the coordinator."""
    from state import task_reminder_use_cases as use_cases
    from tools import reminder_tools

    due_utc = pending.get("due_utc")
    if not due_utc:
        return {"ok": False, "error": "Pending confirmation missing due_utc"}

    kind = pending.get("kind")
    jobs = getattr(reminder_tools, "_jobs", None)
    service = getattr(reminder_tools, "_service", None)

    if kind == "task_with_reminder":
        if jobs is None:
            return {
                "ok": False,
                "error": "Delayed job store is not bound",
            }
        title = (pending.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "Pending title is empty"}
        message = (pending.get("message") or title).strip()
        tags = pending.get("tags") or []
        task, job = use_cases.create_task_with_reminder(
            _store(),
            jobs,
            title=title,
            message=message,
            fire_at=due_utc,
            tags=list(tags),
            source=_default_source,
            service=service,
        )
        print(
            f"[reminder] SCHEDULED id={job.id[:8]} "
            f"fire_at={job.fire_at} task={task.id[:8]} "
            f"msg={message[:48]!r}"
        )
        out = use_cases.result_dicts(task, job)
        out["local_label"] = pending.get("local_label")
        out["confirmed"] = True
        return out

    if kind == "reminder":
        if jobs is None:
            return {
                "ok": False,
                "error": "Delayed job store is not bound",
            }
        message = (pending.get("message") or "").strip()
        if not message:
            return {"ok": False, "error": "Pending message is empty"}
        job = use_cases.create_reminder_only(
            jobs,
            message=message,
            fire_at=due_utc,
            task_id=pending.get("task_id"),
            service=service,
        )
        print(
            f"[reminder] SCHEDULED id={job.id[:8]} "
            f"fire_at={job.fire_at} "
            f"task={job.task_id[:8] if job.task_id else '-'} "
            f"msg={message[:48]!r}"
        )
        out = use_cases.result_dicts(None, job)
        out["local_label"] = pending.get("local_label")
        out["confirmed"] = True
        return out

    return {
        "ok": False,
        "error": f"Unknown pending kind: {kind!r}",
    }


def tasks_confirm_pending(**_kwargs) -> dict:
    """
    Create the *active* pending task/reminder using its frozen due_utc.

    Takes no temporal arguments — any kwargs from the model are ignored.
    After success, the next queued confirmation (if any) is promoted and
    returned as next_pending / next_ask — do not skip to it until the
    user resolves the active one.
    """
    from state.action_coordinator import USER_CONFIRMATION

    if _kwargs:
        print(
            f"[reminder] confirm_pending ignoring unexpected kwargs: "
            f"{sorted(_kwargs)}"
        )

    session = _session_mem()
    pending = session.pending_confirmation
    if not pending:
        return {"ok": False, "error": "No pending confirmation"}

    # Snapshot before resolve so create uses the frozen active payload.
    snapshot = dict(pending)
    created = _create_from_pending(snapshot)
    if created.get("ok") is not True:
        return created

    _resolved, nxt, err = session.actions.resolve_active(USER_CONFIRMATION)
    if err is not None:
        # Created in store but coordinator failed — still report create ok.
        print(f"[reminder] confirm coordinator: {err}")

    created["queue_remaining"] = session.actions.queued_count()
    if nxt is not None:
        created["next_pending"] = dict(nxt.payload)
        created["next_ask"] = nxt.ask
    return created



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
    Create one open undated task (no deadline).

    Dated work must use tasks_propose_deadline then tasks_confirm_pending.
    Do not pass due / due_in_minutes / due_at_local here.
    """
    if any(
        x is not None and x != ""
        for x in (due, due_in_minutes, due_at_local)
    ):
        return {
            "ok": False,
            "error": (
                "Dated tasks require tasks_propose_deadline "
                "(local_datetime) then tasks_confirm_pending — "
                "do not pass due args to tasks_create"
            ),
        }

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    task = _store().create(
        title,
        due=None,
        tags=tag_list,
        source=_default_source,
    )
    return {"ok": True, "task": task.to_dict()}


def tasks_create_many(
    titles: str,
    tags: str | None = None,
) -> dict:
    """
    Create several open undated tasks from a newline- or semicolon-separated list.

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

    Also cancels any pending reminders linked to that task.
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
