"""Host policy: which store the user named, and how 'except' is kept.

The extractor may confuse tasks with reminders. The utterance is the
source of truth for domain and keep-set — never the model's JSON.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


_TASK_WORD = re.compile(
    r"\b(tasks?|tareas?|to-?dos?)\b",
    re.IGNORECASE,
)
_REMINDER_WORD = re.compile(
    r"\b(reminders?|recordatorios?)\b",
    re.IGNORECASE,
)

# "except today" / "excepto las de hoy" is a date keep, not a title.
_EXCEPT_TODAY = re.compile(
    r"(?ix)"
    r"\b(?:except|except\s+for|but\s+keep|menos|salvo|excepto)\s+"
    r"(?:(?:the|las?|los)\s+)?"
    r"(?:"
    r"today(?:'s)?(?:\s+(?:tasks?|tareas?|reminders?|recordatorios?))?"
    r"|hoy(?:\s+(?:tasks?|tareas?|reminders?|recordatorios?))?"
    r"|las?\s+de\s+hoy"
    r"|los\s+de\s+hoy"
    r")"
    r"\s*[.!?]*$"
)

_BULK_DELETE = re.compile(
    r"(?ix)"
    r"\b("
    r"remove|delete|cancel|clear|forget|"
    r"borr\w*|cancel\w*|elimin\w*"
    r")\s+"
    r"("
    r"all|every|todos|todas|mis|the|"
    r"every\s+of\s+these|all\s+of\s+(these|them|my)"
    r")\b"
    r"|\b(except|menos|salvo|excepto)\b"
)

_NEGATED_DELETE = re.compile(
    r"(?i)\b(don'?t|do\s+not|no\s+(?:borres|canceles|elimines))\b",
)

_DELETE_INTENTS = frozenset(
    {
        "delete_reminders",
        "delete_reminders_except",
        "delete_tasks",
        "delete_tasks_except",
    }
)

_LIST_INTENTS = frozenset({"list_tasks", "list_reminders", "list_memory"})

# "List those" / "what are they" after a store list — pronouns, not a new day.
_LIST_FOLLOWUP = re.compile(
    r"(?ix)^\s*"
    r"(?:(?:please|just|por\s+favor)\s+)*"
    r"(?:"
    r"(?:list|show|tell(?:\s+me)?|name|read|repeat|enumerate)"
    r"(?:\s+me)?"
    r"\s+(?:those|them|these|that)"
    r"(?:\s+(?:all|every))?"
    r"(?:\s+(?:pending|open|my))?"
    r"(?:\s+(?:tasks?|tareas?|reminders?|recordatorios?))?"
    r"|"
    r"(?:what|which)\s+(?:are|is)\s+(?:they|those|these|them)"
    r"|"
    r"(?:cu[aá]les?\s+son(?:\s+(?:esas?|esos?|ellas?|ellos))?)"
    r"|"
    r"(?:mostr(?:ame|[aá])|list[aá]|n[oó]mbr[aá]|dec(?:ime|[ií]))"
    r"(?:\s+)?"
    r"(?:las?|los|esas?|esos?|ellas?|ellos)"
    r"(?:\s+(?:todas?|todos?))?"
    r"(?:\s+(?:tareas?|recordatorios?))?"
    r"|"
    r"(?:listal[oa]s|mostramel[oa]s|n[oó]mbral[oa]s)"
    r")"
    r"(?:\s+(?:please|por\s+favor))?"
    r"\s*[.!?]*\s*$"
)

# An explicit new day means this is not "same list as last turn".
_LIST_NEW_DAY = re.compile(
    r"(?ix)\b("
    r"today|tomorrow|yesterday|tonight|"
    r"hoy|ma[nñ]ana|ayer|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[áa]bado|domingo"
    r")\b"
    r"|\b\d{4}-\d{2}-\d{2}\b"
)


@dataclass(frozen=True)
class DeleteOverlay:
    intent: str
    keep_title: str | None
    keep_today: bool


@dataclass(frozen=True)
class ListOverlay:
    intent: str
    local_date: str | None
    inherited: bool = False


def store_domain_from_utterance(user_text: str) -> str | None:
    """'tasks' or 'reminders' when the user named one store, else None."""
    text = user_text or ""
    has_task = bool(_TASK_WORD.search(text))
    has_reminder = bool(_REMINDER_WORD.search(text))
    if has_task and not has_reminder:
        return "tasks"
    if has_reminder and not has_task:
        return "reminders"
    return None


def except_keep_is_today(user_text: str) -> bool:
    return bool(_EXCEPT_TODAY.search((user_text or "").strip()))


def looks_like_bulk_delete(user_text: str) -> bool:
    text = (user_text or "").strip()
    if not text or _NEGATED_DELETE.search(text):
        return False
    return bool(_BULK_DELETE.search(text))


def overlay_delete_plan(
    *,
    intent: str,
    keep_title: str | None,
    user_text: str,
) -> DeleteOverlay:
    """Force domain + except-today from the utterance, not extractor JSON."""
    from state.due_utterance_policy import except_keep_from_utterance

    keep_today = except_keep_is_today(user_text)
    utterance_keep = None if keep_today else except_keep_from_utterance(user_text)
    keep = utterance_keep or (None if keep_today else keep_title)
    domain = store_domain_from_utterance(user_text)
    bulk = looks_like_bulk_delete(user_text)
    has_except = bool(keep_today or keep)

    if not bulk and intent not in _DELETE_INTENTS:
        return DeleteOverlay(intent=intent, keep_title=keep_title, keep_today=False)

    # except-intent without a keep-set is invalid — leave it for the parser
    # to drop (do not widen it into delete-all).
    if (
        intent in {"delete_reminders_except", "delete_tasks_except"}
        and not has_except
    ):
        return DeleteOverlay(intent=intent, keep_title=None, keep_today=False)

    if domain == "tasks":
        return DeleteOverlay(
            intent="delete_tasks_except" if has_except else "delete_tasks",
            keep_title=keep,
            keep_today=keep_today,
        )
    if domain == "reminders":
        return DeleteOverlay(
            intent="delete_reminders_except" if has_except else "delete_reminders",
            keep_title=keep,
            keep_today=keep_today,
        )
    if has_except:
        return DeleteOverlay(
            intent="delete_reminders_except",
            keep_title=keep,
            keep_today=keep_today,
        )
    if intent in _DELETE_INTENTS:
        return DeleteOverlay(
            intent=intent if not keep else (
                "delete_reminders_except"
                if "reminder" in intent
                else "delete_tasks_except"
            ),
            keep_title=keep,
            keep_today=keep_today,
        )
    return DeleteOverlay(intent=intent, keep_title=keep_title, keep_today=False)


def looks_like_list_followup(user_text: str) -> bool:
    """True when the utterance points at the previous inventory, not a new query."""
    text = (user_text or "").strip()
    if not text or _LIST_NEW_DAY.search(text):
        return False
    return bool(_LIST_FOLLOWUP.match(text))


def overlay_list_plan(
    *,
    intent: str,
    local_date: str | None,
    user_text: str,
    last_intent: str | None,
    last_local_date: str | None,
) -> ListOverlay:
    """Reuse the last list scope for 'list those' — never guess today's date."""
    if not looks_like_list_followup(user_text):
        return ListOverlay(intent=intent, local_date=local_date, inherited=False)
    if last_intent not in _LIST_INTENTS:
        return ListOverlay(intent=intent, local_date=local_date, inherited=False)
    inherited_intent = last_intent
    domain = store_domain_from_utterance(user_text)
    if domain == "tasks":
        inherited_intent = "list_tasks"
    elif domain == "reminders":
        inherited_intent = "list_reminders"
    return ListOverlay(
        intent=inherited_intent,
        local_date=last_local_date,
        inherited=True,
    )


def list_scope_from_result(
    *,
    plan_intent: str,
    plan_local_date: str | None,
    result: dict,
) -> tuple[str, str | None] | None:
    """Scope to reuse on the next anaphoric list follow-up."""
    if result.get("ok") is False:
        return None
    action = str(result.get("action") or "")
    if action == "list_day":
        intent = str(result.get("requested") or plan_intent)
        if intent not in _LIST_INTENTS:
            intent = "list_tasks"
        day = str(result.get("local_date") or plan_local_date or "").strip()
        return intent, day or None
    if action in _LIST_INTENTS:
        return action, plan_local_date
    return None
