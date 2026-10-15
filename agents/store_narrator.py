"""Conversational narrator: drafts from backend JSON. No write tools."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from agents.llm_client import (
    LLMClient,
    coerce_chat_message,
    format_inference_stats,
    inference_stats,
)
from agents.store_extractor import StorePlan
from agents.tool_grounding import (
    reminders_cancel_confirmation,
    reminders_list_confirmation,
    tasks_list_confirmation,
)
from config import CTX_LENGTH, MODEL_KEEP_ALIVE

NARRATOR_TEMPERATURE = 0.7
# Same runner as the coordinator (see config.CTX_LENGTH).
NARRATOR_CTX = CTX_LENGTH

_NARRATOR_SYSTEM = (
    "You are Jarvis. Draft a short spoken reply for the user. "
    "You have NO tools. Use ONLY the backend JSON. "
    "Do not invent reminders, tasks, memories, titles, or dates. "
    "If a title is not in the JSON, do not mention it. "
    "Confirm what actually changed and what remains. "
    "For deletes after confirmation, name only what remains — "
    "do not re-list every removed title."
)

_QUOTED = re.compile(r'"([^"]+)"')


def day_view_speech(result: dict[str, Any]) -> str:
    """Deterministic agenda line for one day (tasks + reminders merged)."""
    from features.plain_text import plain_title

    day = str(result.get("day_label") or result.get("local_date") or "that day")
    if result.get("ok") is False:
        return f"Couldn't look that up: {result.get('error', 'error')}"
    items = result.get("items") or []
    if not items:
        return f"Nothing scheduled for {day}."
    lines: list[str] = []
    for row in items:
        title = plain_title(str(row.get("title") or "")) or "untitled"
        clock = str(row.get("clock") or "").strip()
        lines.append(f'"{title}" at {clock}' if clock else f'"{title}"')
    if len(lines) == 1:
        return f"For {day} you have: {lines[0]}."
    return f"For {day} you have: " + "; ".join(lines) + "."


def host_store_speech(plan: StorePlan, result: dict[str, Any]) -> str:
    """Deterministic fallback spoken from the store snapshot."""
    action = str(result.get("action") or plan.intent)
    if action == "list_day":
        return day_view_speech(result)
    if result.get("proposed") is True and (result.get("ask") or "").strip():
        return str(result["ask"]).strip()
    if action in {
        "delete_reminders",
        "delete_reminders_except",
        "delete_tasks",
        "delete_tasks_except",
    }:
        if result.get("message") and not result.get("cancelled_jobs"):
            return str(result["message"])
        spoken = reminders_cancel_confirmation(result)
        if spoken:
            return spoken
    if action == "list_reminders":
        spoken = reminders_list_confirmation(result)
        if spoken:
            return spoken
    if action == "list_tasks":
        spoken = tasks_list_confirmation(result)
        if spoken:
            return spoken
    if action in {"list_memory", "recall_memory"}:
        entries = result.get("entries") or []
        if result.get("ok") is False:
            return f"Couldn't look that up: {result.get('error', 'error')}"
        if not entries:
            return "I don't have any stored memories matching that."
        bits: list[str] = []
        for entry in entries[:5]:
            content = str(entry.get("content") or "").strip()
            if content:
                bits.append(content)
        if not bits:
            return "I don't have any stored memories matching that."
        if len(bits) == 1:
            return f"I remember: {bits[0]}."
        body = "; ".join(bits)
        return f"I remember: {body}."
    if result.get("ok") is False:
        return str(result.get("error") or "I couldn't do that.")
    return "Done."


def _allowed_phrases(result: dict[str, Any]) -> set[str]:
    phrases: set[str] = set()
    for title in result.get("deleted_titles") or []:
        text = str(title).strip()
        if text:
            phrases.add(text.casefold())
    for row in result.get("remaining_reminders") or []:
        text = str(row.get("title") or "").strip()
        if text:
            phrases.add(text.casefold())
    for job in (result.get("cancelled_jobs") or []) + (result.get("jobs") or []):
        payload = job.get("payload") or {}
        for key in ("title",):
            text = str(job.get(key) or "").strip()
            if text:
                phrases.add(text.casefold())
        text = str(payload.get("message") or "").strip()
        if text:
            phrases.add(text.casefold())
    for task in result.get("tasks") or []:
        text = str(task.get("title") or "").strip()
        if text:
            phrases.add(text.casefold())
    for entry in result.get("entries") or []:
        text = str(entry.get("content") or "").strip()
        if text:
            phrases.add(text.casefold())
    return phrases


def narrator_invented_titles(answer: str, result: dict[str, Any]) -> bool:
    """True when quoted titles are not in the backend payload."""
    allowed = _allowed_phrases(result)
    if not allowed:
        # Empty store: any quoted leftover name is invented.
        return bool(_QUOTED.search(answer or ""))
    for quoted in _QUOTED.findall(answer or ""):
        needle = quoted.strip().casefold()
        if not needle:
            continue
        if needle in allowed:
            continue
        if any(needle in phrase or phrase in needle for phrase in allowed):
            continue
        return True
    return False


def narrate_store_result(
    llm: LLMClient,
    *,
    user_text: str,
    plan: StorePlan,
    result: dict[str, Any],
    model: str | None,
    on_delta: Callable[[str], None] | None = None,
) -> str:
    fallback = host_store_speech(plan, result)
    if result.get("action") in {"list_day", "list_tasks", "list_reminders"}:
        # Inventory answers must be the actual titles (or an empty day).
        # The narrator has drifted to count-only ("still 28 tasks, no
        # change") when the user asked to hear the list.
        if on_delta is not None and fallback:
            on_delta(fallback)
        return fallback
    payload = json.dumps(result, default=str, ensure_ascii=False)
    messages = [
        {"role": "system", "content": _NARRATOR_SYSTEM},
        {
            "role": "user",
            "content": (
                f"The user said: {user_text}\n\n"
                f"The database already ran. Real result:\n{payload}\n\n"
                "Confirm to the user what actually happened. "
                "Do not invent items."
            ),
        },
    ]
    start = time.perf_counter()
    try:
        response = llm.chat(
            messages,
            tools=None,
            model=model,
            options={
                "temperature": NARRATOR_TEMPERATURE,
                "num_ctx": NARRATOR_CTX,
            },
            keep_alive=MODEL_KEEP_ALIVE,
        )
    except Exception as exc:
        print(f"[store:narrator] failed ({exc}); using host speech")
        answer = fallback
    else:
        print(
            "[store:narrator] "
            + format_inference_stats(
                inference_stats(response),
                wall_seconds=time.perf_counter() - start,
            )
        )
        assistant = coerce_chat_message(
            getattr(response, "message", response),
            default_role="assistant",
        )
        answer = (assistant.get("content") or "").strip() or fallback
        if narrator_invented_titles(answer, result):
            print("[store:narrator] invented titles — replacing with host speech")
            answer = fallback

    if on_delta is not None and answer:
        on_delta(answer)
    return answer
