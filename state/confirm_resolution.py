"""Host-owned yes/no on the active pending. The LLM never sees this turn."""

from __future__ import annotations

from typing import Any


def try_host_resolve(user_text: str) -> str | None:
    """Apply a bare yes/no to the frozen pending args.

    Returns the spoken sentence, or None when the utterance is not a
    confirmation verdict (correction / new request still go to the model).
    """
    from agents.tool_grounding import (
        _is_affirmative,
        _is_bare_resolution,
        _is_discard,
        reminders_cancel_confirmation,
        tasks_complete_confirmation,
        tasks_confirm_pending_confirmation,
        tasks_discard_pending_confirmation,
        tasks_list_confirmation,
    )
    from tools import task_tools

    try:
        session = task_tools._session_mem()
    except RuntimeError:
        return None
    pending = session.pending_confirmation
    if not pending:
        return None
    if not _is_bare_resolution(user_text):
        return None

    snapshot = {k: v for k, v in pending.items() if k != "action_id"}
    if _is_affirmative(user_text):
        result = task_tools.tasks_confirm_pending()
        return _speech_confirmed(snapshot, result, {
            "reminders_cancel_confirmation": reminders_cancel_confirmation,
            "tasks_complete_confirmation": tasks_complete_confirmation,
            "tasks_confirm_pending_confirmation": (
                tasks_confirm_pending_confirmation
            ),
            "tasks_list_confirmation": tasks_list_confirmation,
        })
    if _is_discard(user_text):
        result = task_tools.tasks_discard_pending()
        return _speech_discarded(snapshot, result, tasks_discard_pending_confirmation)
    return None


def _speech_confirmed(
    snapshot: dict[str, Any],
    result: dict[str, Any],
    confirmers: dict,
) -> str:
    kind = str(snapshot.get("kind") or result.get("kind") or "")
    if kind in {"delete_reminders", "delete_tasks"}:
        spoken = confirmers["reminders_cancel_confirmation"](result)
        if spoken:
            return spoken
    if kind == "complete_task":
        spoken = confirmers["tasks_complete_confirmation"](result)
        if spoken:
            return spoken
    if kind in {"create_task", "create_tasks"}:
        spoken = _create_task_speech(result)
        if spoken:
            return spoken
    if kind == "reschedule_reminder":
        from agents.tool_grounding import tasks_reschedule_reminder_confirmation

        spoken = tasks_reschedule_reminder_confirmation(result)
        if spoken:
            return spoken
    spoken = confirmers["tasks_confirm_pending_confirmation"](result)
    if spoken:
        return spoken
    return str(result.get("error") or "Done.")


def _speech_discarded(
    snapshot: dict[str, Any],
    result: dict[str, Any],
    discard_confirmer,
) -> str:
    kind = str(snapshot.get("kind") or "")
    if result.get("ok") is not True:
        return discard_confirmer(result) or "Couldn't cancel that."
    if kind in {"delete_reminders", "delete_tasks"}:
        return "Okay, I won't delete those."
    if kind == "complete_task":
        return "Okay, I won't mark that complete."
    if kind in {"create_task", "create_tasks"}:
        return "Okay, I won't add that."
    if kind == "reschedule_reminder":
        return "Okay, I won't move that reminder."
    return discard_confirmer(result) or "Okay, cancelled that proposal."


def _create_task_speech(result: dict[str, Any]) -> str | None:
    if result.get("ok") is not True:
        return f"Couldn't add that: {result.get('error', 'error')}"
    tasks = result.get("tasks") or []
    task = result.get("task")
    if task:
        tasks = [task]
    titles = [
        str(t.get("title") or "").strip()
        for t in tasks
        if str(t.get("title") or "").strip()
    ]
    if not titles:
        return "Done — task added."
    if len(titles) == 1:
        return f'Done — added "{titles[0]}".'
    body = ", ".join(f'"{t}"' for t in titles)
    return f"Done — added {body}."


def mutation_ask(*, noun: str, targets: list[str], keepers: list[str]) -> str:
    """Deterministic ask listing the exact titles that will change."""
    if not targets:
        return f"There are no {noun} to change. Is that correct?"
    listed = ", ".join(f'"{t}"' for t in targets)
    if len(targets) == 1:
        head = f'I\'ll remove the {noun[:-1] if noun.endswith("s") else noun} {listed}'
    else:
        head = f"I'll remove these {len(targets)} {noun}: {listed}"
    if keepers:
        kept = ", ".join(f'"{t}"' for t in keepers)
        if len(keepers) == 1:
            head += f". I'll keep {kept}"
        else:
            head += f". I'll keep: {kept}"
    return head + ". Is that correct?"
