"""Agent-facing tools over TaskStore. The store is Jarvis-owned.

Natural-language temporal understanding stays in the model. This module
provides a read-only clock, deterministic local→UTC conversion, and
propose / revise / confirm for dated creates.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Literal, Mapping

from state.confirm_args import stamp_args, verify_args
from state.confirm_resolution import mutation_ask
from state.due_utterance_policy import (
    CODE_TIME_UNKNOWN,
    authorize_dated_propose,
    authorize_due_shape,
    is_missing_clock_error,
    time_ask_for,
)
from state.models import ResolveResult, Task, TaskStatus
from state.session_memory import SessionMemory
from state.task_store import TaskStore
from tools.datetime_convert import (
    DEFAULT_TIMEZONE,
    get_current_datetime_payload,
    resolve_due_fields,
)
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

    Call for absolute anchors (tomorrow, at 9, weekdays). Do not invent
    now or UTC. For "in N units", use due_type=relative on propose —
    do not compute the absolute yourself.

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
    due_type: str,
    title: str = "",
    message: str | None = None,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: str | None = None,
    tags: list[str] | None = None,
    task_id: str | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any] | None, dict | None]:
    # Contract: a clock the user said ("9pm") must arrive as an absolute
    # due. now+1day is not "tomorrow at 9pm"; make the model resend.
    shape = authorize_due_shape(turn_user_text(), due_type)
    if not shape.ok:
        return None, {"ok": False, "error": shape.error, "code": shape.code}
    due, due_utc, local_label, err = resolve_due_fields(
        due_type=due_type,
        local_datetime=local_datetime,
        relative_amount=relative_amount,
        relative_unit=relative_unit,
        timezone_name=user_timezone(),
        now=now,
    )
    if err is not None:
        if is_missing_clock_error(err.get("error") if isinstance(err, dict) else None):
            ask = time_ask_for(turn_user_text())
            return None, {
                "ok": False,
                "error": err.get("error") if isinstance(err, dict) else str(err),
                "code": CODE_TIME_UNKNOWN,
                "ask": ask,
            }
        return None, err
    assert due is not None and due_utc is not None and local_label is not None
    pending: dict[str, Any] = {
        "kind": kind,
        "title": (title or "").strip(),
        "message": (message or title or "").strip(),
        "due": due,
        "timezone": user_timezone(),
        "due_utc": due_utc,
        "local_label": local_label,
    }
    # Convenience mirrors for revise/grounding (absolute only).
    if due["type"] == "absolute":
        pending["local_datetime"] = due["local_datetime"]
    if tags is not None:
        pending["tags"] = list(tags)
    if task_id is not None:
        pending["task_id"] = task_id
    pending = stamp_args(pending, _create_args(pending))
    return pending, None


def _create_args(pending: Mapping[str, Any]) -> dict[str, Any]:
    args: dict[str, Any] = {
        "kind": pending.get("kind") or "task_with_reminder",
        "title": pending.get("title") or "",
        "message": pending.get("message") or "",
        "due_utc": pending.get("due_utc"),
        "timezone": pending.get("timezone") or user_timezone(),
    }
    if pending.get("tags") is not None:
        args["tags"] = list(pending["tags"])
    if pending.get("task_id") is not None:
        args["task_id"] = pending["task_id"]
    return args


def _proposal_ask(pending: dict[str, Any]) -> str:
    pre = (pending.get("ask") or "").strip()
    kind = str(pending.get("kind") or "")
    if kind not in {"task_with_reminder", "reminder"} and pre:
        return pre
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


_CREATE_CONFIRM_KINDS = frozenset({"task_with_reminder", "reminder"})


def _same_confirmation_target(
    active_payload: dict[str, Any],
    new_payload: dict[str, Any],
) -> bool:
    """True when a new propose is really a correction of the active one."""
    kind = active_payload.get("kind") or ""
    if kind not in _CREATE_CONFIRM_KINDS:
        return False
    if kind != (new_payload.get("kind") or ""):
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


_ACTIVE_BLOCK_ERROR = (
    "Another confirmation is already active. Finish it with "
    "tasks_confirm_pending, tasks_revise_pending, or "
    "tasks_discard_pending first — then propose the next item. "
    "Do not batch-propose multiple items at once."
)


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
    # Correction of the active action must revise — never a second pending.
    if active is not None and _same_confirmation_target(
        active.payload, pending
    ):
        print(
            f"[reminder] propose→revise active id={active.id[:8]} "
            f"(same target; not a new pending)"
        )
        out = session.actions.revise_active(
            USER_CONFIRMATION,
            payload=pending,
            ask=ask,
        )
        out["revised"] = True
        out["propose_rerouted"] = True
        return out
    # Defense: at most one confirmation pending (no task/reminder queue).
    if active is not None:
        return {
            "ok": False,
            "error": _ACTIVE_BLOCK_ERROR,
            "active": dict(active.payload),
            "active_ask": active.ask,
        }
    return session.actions.submit(
        kind=kind,
        payload=pending,
        ask=ask,
        requires=frozenset({USER_CONFIRMATION}),
    )


def propose_store_mutation(
    *,
    kind: str,
    args: Mapping[str, Any],
    ask: str,
    extra: Mapping[str, Any] | None = None,
) -> dict:
    """Freeze mutation args and ask. Does not write the store."""
    pending: dict[str, Any] = dict(extra or {})
    pending["kind"] = kind
    pending["ask"] = ask
    pending = stamp_args(pending, args)
    return _submit_confirmation(kind=kind, pending=pending)


def tasks_propose_deadline(
    title: str,
    due_type: DueType,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: RelativeUnit | None = None,
    message: str | None = None,
    tags: str | None = None,
) -> dict:
    """
    Propose a dated task+reminder for user confirmation. Does NOT create.

    Only one confirmation may be active. Propose the next item only after
    the active one is confirmed or discarded (do not batch-propose).

    IMPORTANT: Optional does NOT mean "fill with a default value".
    Do not send irrelevant optional fields. Omit them entirely.

    ABSOLUTE example (include ONLY these due fields):
      due_type="absolute", local_datetime="2026-09-29T09:00:00"
      Do NOT include relative_amount or relative_unit.

    RELATIVE example (include ONLY these due fields):
      due_type="relative", relative_amount=10, relative_unit="minutes"
      Do NOT include local_datetime.

    Args:
        title: Short task title.
        due_type: Discriminator. Must be "absolute" or "relative".
        local_datetime: ONLY when due_type="absolute". Naive local
            YYYY-MM-DDTHH-MM or with seconds. When due_type="relative",
            OMIT this field entirely.
        relative_amount: ONLY when due_type="relative". Positive integer.
            When due_type="absolute", OMIT this field entirely. Do NOT
            send 0 as a placeholder.
        relative_unit: ONLY when due_type="relative". One of seconds,
            minutes, hours, days, weeks, months, years. When
            due_type="absolute", OMIT this field entirely. Do NOT send
            "minutes" as a placeholder.
        message: Reminder text spoken later (same language as the user).
            OMIT if unused — do not send an empty string placeholder.
        tags: Optional comma-separated tags. OMIT if unused — do not
            send an empty string placeholder.
    """
    time_gate = authorize_dated_propose(turn_user_text())
    if not time_gate.ok:
        return {
            "ok": False,
            "error": time_gate.error,
            "code": time_gate.code,
            "ask": time_gate.ask,
        }
    if not (title or "").strip():
        return {"ok": False, "error": "title is required"}
    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    pending, err = _build_pending(
        kind="task_with_reminder",
        due_type=due_type,
        local_datetime=local_datetime,
        relative_amount=relative_amount,
        relative_unit=relative_unit,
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
    due_type: DueType,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: RelativeUnit | None = None,
    task_id: str | None = None,
) -> dict:
    """
    Propose a standalone reminder for confirmation. Does NOT create.

    Only one confirmation may be active at a time.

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
    time_gate = authorize_dated_propose(turn_user_text())
    if not time_gate.ok:
        return {
            "ok": False,
            "error": time_gate.error,
            "code": time_gate.code,
            "ask": time_gate.ask,
        }
    if not (message or "").strip():
        return {"ok": False, "error": "message is required"}
    pending, err = _build_pending(
        kind="reminder",
        due_type=due_type,
        local_datetime=local_datetime,
        relative_amount=relative_amount,
        relative_unit=relative_unit,
        title="",
        message=message.strip(),
        task_id=task_id,
    )
    if err is not None:
        return err
    assert pending is not None
    return _submit_confirmation(kind="reminder", pending=pending)


def _due_args_provided(
    due_type: str | None,
    local_datetime: str | None,
    relative_amount: int | None,
    relative_unit: str | None,
) -> bool:
    if due_type is not None and str(due_type).strip():
        return True
    if local_datetime is not None and str(local_datetime).strip():
        return True
    if relative_amount is not None:
        return True
    if relative_unit is not None and str(relative_unit).strip():
        return True
    return False


def tasks_revise_pending(
    title: str | None = None,
    message: str | None = None,
    due_type: DueType | None = None,
    local_datetime: str | None = None,
    relative_amount: int | None = None,
    relative_unit: RelativeUnit | None = None,
) -> dict:
    """
    Update the *active* pending proposal (correction). Still does NOT create.

    Pass only fields that change. Omit all due_* fields to keep the
    frozen due. When changing time, pass a full due_type discriminator.

    IMPORTANT: Optional does NOT mean "fill with a default value".
    Do not send irrelevant optional fields.

    Args:
        title: New title, or OMIT to keep current.
        message: New message, or OMIT to keep current.
        due_type: When changing time: "absolute" or "relative". OMIT to
            keep the frozen due.
        local_datetime: ONLY with due_type="absolute". OMIT otherwise.
        relative_amount: ONLY with due_type="relative". OMIT otherwise.
            Do NOT send 0 as a placeholder.
        relative_unit: ONLY with due_type="relative". OMIT otherwise.
            Do NOT send "minutes" as a placeholder.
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

    if _due_args_provided(
        due_type, local_datetime, relative_amount, relative_unit
    ):
        if not (due_type and str(due_type).strip()):
            return {
                "ok": False,
                "error": (
                    "Changing due requires due_type "
                    "('absolute' or 'relative')"
                ),
            }
        pending, err = _build_pending(
            kind=kind,
            due_type=str(due_type).strip(),
            local_datetime=local_datetime,
            relative_amount=relative_amount,
            relative_unit=relative_unit,
            title=new_title,
            message=new_message,
            tags=current.get("tags"),
            task_id=current.get("task_id"),
        )
        if err is not None:
            return err
        assert pending is not None
    else:
        # Keep frozen due from the active pending.
        pending = {
            "kind": kind,
            "title": new_title,
            "message": new_message,
            "due": dict(current["due"]) if current.get("due") else None,
            "timezone": current.get("timezone") or user_timezone(),
            "due_utc": current.get("due_utc"),
            "local_label": current.get("local_label"),
        }
        if current.get("local_datetime"):
            pending["local_datetime"] = current["local_datetime"]
        if current.get("tags") is not None:
            pending["tags"] = list(current["tags"])
        if current.get("task_id") is not None:
            pending["task_id"] = current["task_id"]
        if not pending.get("due_utc"):
            return {"ok": False, "error": "pending has no due_utc"}
        if pending.get("due") is None:
            # Legacy pending without nested due — rebuild from local_datetime.
            legacy_local = current.get("local_datetime") or ""
            if not legacy_local:
                return {"ok": False, "error": "pending has no due"}
            rebuilt, err = _build_pending(
                kind=kind,
                due_type="absolute",
                local_datetime=legacy_local,
                title=new_title,
                message=new_message,
                tags=current.get("tags"),
                task_id=current.get("task_id"),
            )
            if err is not None:
                return err
            assert rebuilt is not None
            pending = rebuilt

    pending = stamp_args(pending, _create_args(pending))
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
    Discard the active confirmation without creating.

    After discard, propose the next remaining item from the original
    request if any (do not rely on a host queue).
    """
    from state.action_coordinator import USER_CONFIRMATION

    if _kwargs:
        print(
            f"[reminder] discard_pending ignoring unexpected kwargs: "
            f"{sorted(_kwargs)}"
        )
    session = _session_mem()
    discarded, _nxt, err = session.actions.discard_active(USER_CONFIRMATION)
    if err is not None:
        return err
    assert discarded is not None
    return {
        "ok": True,
        "discarded": True,
        "action_id": discarded.id,
        "queue_remaining": session.actions.queued_count(),
    }


def _create_from_args(args: dict[str, Any], pending: dict[str, Any]) -> dict:
    """Persist a dated create from frozen args. Does not touch the coordinator."""
    from state import task_reminder_use_cases as use_cases
    from tools import reminder_tools

    due_utc = args.get("due_utc") or pending.get("due_utc")
    if not due_utc:
        return {"ok": False, "error": "Pending confirmation missing due_utc"}

    kind = args.get("kind") or pending.get("kind")
    jobs = getattr(reminder_tools, "_jobs", None)
    service = getattr(reminder_tools, "_service", None)

    if kind == "task_with_reminder":
        if jobs is None:
            return {
                "ok": False,
                "error": "Delayed job store is not bound",
            }
        title = (args.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "Pending title is empty"}
        message = (args.get("message") or title).strip()
        tags = args.get("tags") or []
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
        out["kind"] = kind
        return out

    if kind == "reminder":
        if jobs is None:
            return {
                "ok": False,
                "error": "Delayed job store is not bound",
            }
        message = (args.get("message") or "").strip()
        if not message:
            return {"ok": False, "error": "Pending message is empty"}
        job = use_cases.create_reminder_only(
            jobs,
            message=message,
            fire_at=due_utc,
            task_id=args.get("task_id"),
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
        out["kind"] = kind
        return out

    return {
        "ok": False,
        "error": f"Unknown pending kind: {kind!r}",
    }


def _apply_pending(pending: dict[str, Any]) -> dict:
    """Mutate using ONLY the frozen args snapshot."""
    args, ferr = verify_args(pending)
    if ferr:
        # Legacy create payloads (tests / crash orphans) without a stamp.
        kind = pending.get("kind")
        if pending.get("due_utc") and kind in {
            None,
            "task_with_reminder",
            "reminder",
        }:
            args = _create_args(pending)
        else:
            return {"ok": False, "error": ferr}

    kind = str(args.get("kind") or pending.get("kind") or "")
    if kind in {"task_with_reminder", "reminder"}:
        out = _create_from_args(args, pending)
    elif kind == "delete_reminders":
        from tools import reminder_tools

        out = reminder_tools.apply_cancel_ids(list(args.get("job_ids") or []))
    elif kind == "delete_tasks":
        out = _apply_delete_tasks(list(args.get("task_ids") or []))
    elif kind == "complete_task":
        out = _complete_with_reminders(str(args.get("task_id") or ""))
    elif kind == "create_task":
        out = _create_undated_now(
            str(args.get("title") or ""),
            list(args.get("tags") or []),
        )
    elif kind == "create_tasks":
        out = _create_undated_many_now(
            list(args.get("titles") or []),
            list(args.get("tags") or []),
        )
    elif kind == "reschedule_reminder":
        from tools import reminder_tools

        out = reminder_tools.apply_reschedule(
            task_id=args.get("task_id"),
            job_id=args.get("job_id"),
            fire_at=str(args.get("due_utc") or ""),
        )
    else:
        out = {"ok": False, "error": f"Unknown pending kind: {kind!r}"}

    if isinstance(out, dict):
        out = dict(out)
        out["kind"] = kind
        out["args"] = dict(args)
        out["args_fingerprint"] = pending.get("args_fingerprint") or ""
        if out.get("ok") is True:
            out["confirmed"] = True
    return out


def _create_undated_now(title: str, tags: list[str]) -> dict:
    cleaned = (title or "").strip()
    if not cleaned:
        return {"ok": False, "error": "Pending title is empty"}
    task = _store().create(
        cleaned,
        due=None,
        tags=list(tags),
        source=_default_source,
    )
    return {"ok": True, "task": task.to_dict()}


def _create_undated_many_now(titles: list[str], tags: list[str]) -> dict:
    parts = [str(t).strip() for t in titles if str(t).strip()]
    if not parts:
        return {"ok": False, "error": "No titles provided"}
    created = _store().create_many(
        parts,
        tags=list(tags),
        source=_default_source,
    )
    return {
        "ok": True,
        "count": len(created),
        "tasks": [t.to_dict() for t in created],
    }


def _apply_delete_tasks(task_ids: list[str]) -> dict:
    from state import task_reminder_use_cases as use_cases
    from tools import reminder_tools

    jobs = getattr(reminder_tools, "_jobs", None)
    service = getattr(reminder_tools, "_service", None)
    cancelled_tasks = []
    cancelled_jobs = []
    for task_id in task_ids:
        if not task_id:
            continue
        if jobs is not None:
            task, linked = use_cases.cancel_task_and_cancel_reminder(
                _store(),
                jobs,
                task_id,
                service=service,
            )
        else:
            task = _store().cancel(task_id)
            linked = []
        if task is None:
            continue
        cancelled_tasks.append(task)
        cancelled_jobs.extend(linked)
    remaining_tasks = [t.to_dict() for t in _store().list(status="open")]
    remaining_jobs = reminder_tools._remaining_jobs() if jobs is not None else []
    return {
        "ok": True,
        "count": len(cancelled_tasks),
        "cancelled_tasks": [t.to_dict() for t in cancelled_tasks],
        "cancelled_jobs": [
            j.to_dict() if hasattr(j, "to_dict") else j
            for j in cancelled_jobs
        ],
        "remaining": remaining_jobs,
        "remaining_tasks": remaining_tasks,
        "deleted_titles": [t.title for t in cancelled_tasks],
    }


def tasks_confirm_pending(**_kwargs) -> dict:
    """
    Create the *active* pending task/reminder using its frozen due_utc.

    Takes no temporal arguments — any kwargs from the model are ignored.
    After success there is no host-queued next item: if the original
    request had more reminders, propose the next one yourself.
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

    # Snapshot before resolve so apply uses the frozen active payload.
    snapshot = {k: v for k, v in pending.items() if k != "action_id"}
    applied = _apply_pending(snapshot)
    if applied.get("ok") is not True:
        return applied

    _resolved, _nxt, err = session.actions.resolve_active(USER_CONFIRMATION)
    if err is not None:
        # Mutated in store but coordinator failed — still report ok.
        print(f"[reminder] confirm coordinator: {err}")

    applied["queue_remaining"] = session.actions.queued_count()
    return applied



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
                "(due_type + absolute or relative fields) then "
                "tasks_confirm_pending — do not pass due args to "
                "tasks_create"
            ),
        }

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]
    from features.plain_text import plain_title

    cleaned = plain_title(title) or (title or "").strip()
    if not cleaned:
        return {"ok": False, "error": "title is required"}
    ask = f'I\'ll add the task "{cleaned}". Is that correct?'
    return propose_store_mutation(
        kind="create_task",
        args={"kind": "create_task", "title": cleaned, "tags": tag_list},
        ask=ask,
        extra={"title": cleaned},
    )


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
    from features.plain_text import plain_title

    cleaned = [
        plain_title(p) or p
        for p in parts
        if (plain_title(p) or p)
    ]
    listed = ", ".join(f'"{t}"' for t in cleaned)
    if len(cleaned) == 1:
        ask = f'I\'ll add the task {listed}. Is that correct?'
    else:
        ask = (
            f"I'll add these {len(cleaned)} tasks: {listed}. "
            "Is that correct?"
        )
    return propose_store_mutation(
        kind="create_tasks",
        args={"kind": "create_tasks", "titles": cleaned, "tags": tag_list},
        ask=ask,
        extra={"titles": cleaned},
    )


def tasks_list(status: str = "open", local_date: str | None = None) -> dict:
    """
    List tasks by status, optionally only those due on one day.

    Args:
        status: open, done, cancelled, or all.
        local_date: Calendar day in the user's timezone as YYYY-MM-DD
            when the user scopes the question to a day ("today",
            "tomorrow", "on Friday"). Take the date from the "Current
            datetime" lines. OMIT to list everything.
    """
    from tools.datetime_convert import (
        format_day_label,
        parse_local_date,
        stored_in_local_day,
    )

    filter_status, err = _status_filter(status)
    if err is not None:
        return err

    tasks = _store().list(status=filter_status)
    out: dict[str, Any] = {"ok": True}
    if local_date is not None and str(local_date).strip():
        day = parse_local_date(local_date)
        if day is None:
            return {
                "ok": False,
                "error": (
                    "local_date must be YYYY-MM-DD (the calendar day in "
                    "the user's timezone), or be omitted to list everything."
                ),
            }
        tz = user_timezone()
        tasks = [
            t for t in tasks
            if t.due and stored_in_local_day(str(t.due), day, tz)
        ]
        out["local_date"] = day.isoformat()
        out["day_label"] = format_day_label(day, tz)
    out["count"] = len(tasks)
    out["tasks"] = [t.to_dict() for t in tasks]
    return out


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
    Propose marking a task done by id, or by a distinctive title substring.

    Confirm with tasks_confirm_pending. Also cancels linked reminders.
    """
    store = _store()
    resolved_id = task_id
    task = None
    if resolved_id:
        task = store.get(resolved_id)
        if task is None:
            return {"ok": False, "error": f"Unknown task id: {resolved_id}"}
        if task.status != "open":
            return {
                "ok": False,
                "error": f"Task is not open (status={task.status})",
            }
    else:
        if not title_contains:
            return {
                "ok": False,
                "error": "Provide task_id or title_contains",
            }
        resolved = _from_matches(
            store.find(title_contains=title_contains, status="open")
        )
        if resolved.status == "ambiguous":
            return {
                "ok": False,
                "error": "ambiguous",
                "candidates": [t.to_dict() for t in resolved.candidates],
            }
        if resolved.status != "matched" or resolved.task is None:
            return {"ok": False, "error": "No matching open task"}
        task = resolved.task
        resolved_id = task.id

    title = task.title if task is not None else "that"
    ask = f'I\'ll mark "{title}" complete. Is that correct?'
    return propose_store_mutation(
        kind="complete_task",
        args={"kind": "complete_task", "task_id": resolved_id, "title": title},
        ask=ask,
        extra={"title": title, "task_id": resolved_id},
    )


def preview_task_cancel(
    *,
    keep_title: str | None = None,
    keep_today: bool = False,
    all_open: bool = False,
    task_ids: list[str] | None = None,
    title_contains: str | None = None,
) -> dict:
    """Resolve which open tasks would be cancelled. Does not mutate."""
    from tools.datetime_convert import (
        get_current_datetime_payload,
        parse_local_date,
        stored_in_local_day,
    )

    store = _store()
    open_tasks = store.list(status="open")
    keepers: list = []
    targets: list = []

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
        for task in open_tasks:
            due = str(task.due or "")
            if due and stored_in_local_day(due, day, tz):
                keepers.append(task)
            else:
                targets.append(task)
    elif (keep_title or "").strip():
        needle = keep_title.casefold().strip()
        for task in open_tasks:
            hay = " ".join([task.title, *(task.tags or [])]).casefold()
            if needle in hay:
                keepers.append(task)
            else:
                targets.append(task)
        if not keepers:
            return {
                "ok": False,
                "error": (
                    f"except {keep_title!r} matched no open task "
                    "— nothing was cancelled"
                ),
                "code": "except_not_found",
                "targets": [],
                "keepers": [],
            }
    elif task_ids:
        wanted = {str(i).strip() for i in task_ids if str(i).strip()}
        by_id = {t.id: t for t in open_tasks}
        missing = [i for i in wanted if i not in by_id]
        targets = [by_id[i] for i in wanted if i in by_id]
        if missing and not targets:
            return {
                "ok": False,
                "error": f"Unknown task id: {missing[0]}",
                "code": "not_found",
                "targets": [],
                "keepers": [],
            }
    elif (title_contains or "").strip():
        resolved = _from_matches(
            store.find(title_contains=title_contains, status="open")
        )
        if resolved.status == "ambiguous":
            return {
                "ok": False,
                "error": "ambiguous",
                "code": "ambiguous",
                "candidates": [t.to_dict() for t in resolved.candidates],
                "targets": [],
                "keepers": [],
            }
        if resolved.status != "matched" or resolved.task is None:
            return {
                "ok": False,
                "error": "No matching open task",
                "code": "not_found",
                "targets": [],
                "keepers": [],
            }
        targets = [resolved.task]
    elif all_open:
        targets = list(open_tasks)
    else:
        return {
            "ok": False,
            "error": "Provide task ids, title_contains, or all_open=True",
            "targets": [],
            "keepers": [],
        }

    return {
        "ok": True,
        "targets": targets,
        "keepers": keepers,
    }


def tasks_cancel(
    task_id: str | None = None,
    task_ids: str | None = None,
    title_contains: str | None = None,
    all_open: bool = False,
    except_contains: str | None = None,
    keep_today: bool = False,
) -> dict:
    """
    Propose cancelling open task(s). Speak the ask; confirm to apply.

    Does not touch standalone reminders. Linked reminders of cancelled
    tasks are removed only after confirm, using the frozen task ids.
    """
    from state.store_intent_policy import store_domain_from_utterance
    from tools.turn_context import turn_user_text

    domain = store_domain_from_utterance(turn_user_text())
    if domain == "reminders":
        return {
            "ok": False,
            "error": (
                "The user asked about reminders, not tasks. "
                "Call reminders_cancel instead."
            ),
            "code": "wrong_store",
        }

    ids = [
        part.strip()
        for part in str(task_ids or "").split(",")
        if part.strip()
    ]
    if task_id:
        ids.append(task_id.strip())

    preview = preview_task_cancel(
        keep_title=except_contains,
        keep_today=keep_today,
        all_open=all_open or bool(except_contains) or keep_today,
        task_ids=ids or None,
        title_contains=title_contains,
    )
    if preview.get("ok") is not True:
        return {
            **preview,
            "cancelled_jobs": [],
            "remaining_tasks": [t.to_dict() for t in _store().list(status="open")],
        }

    targets = list(preview.get("targets") or [])
    keepers = list(preview.get("keepers") or [])
    if not targets:
        remaining = [t.to_dict() for t in _store().list(status="open")]
        if not remaining:
            return {
                "ok": True,
                "count": 0,
                "proposed": False,
                "cancelled_jobs": [],
                "remaining_tasks": [],
                "error": None,
                "message": "You don't have any open tasks.",
            }
        return {
            "ok": True,
            "count": 0,
            "proposed": False,
            "cancelled_jobs": [],
            "remaining_tasks": remaining,
            "message": "Nothing to remove — those tasks stay.",
        }

    titles = [t.title for t in targets]
    keep_titles = [t.title for t in keepers]
    ask = mutation_ask(noun="tasks", targets=titles, keepers=keep_titles)
    return propose_store_mutation(
        kind="delete_tasks",
        args={
            "kind": "delete_tasks",
            "task_ids": [t.id for t in targets],
            "titles": titles,
            "keep_titles": keep_titles,
        },
        ask=ask,
        extra={"titles": titles, "keep_titles": keep_titles},
    )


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
