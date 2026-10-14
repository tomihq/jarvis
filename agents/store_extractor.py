"""Store-intent extractor: utterance → JSON. No tools, no chat history."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from agents.llm_client import (
    LLMClient,
    coerce_chat_message,
    format_inference_stats,
    inference_stats,
)
from agents.prompt_builder import PROMPTS_DIR
from config import CTX_LENGTH, MODEL_KEEP_ALIVE
from tools.datetime_convert import parse_local_date

EXTRACTOR_TEMPERATURE = 0.0
# Same runner as the coordinator: a smaller num_ctx here would make Ollama
# reload the model before and after every extractor call.
EXTRACTOR_CTX = CTX_LENGTH

STORE_INTENTS = frozenset(
    {
        "list_reminders",
        "delete_reminders",
        "delete_reminders_except",
        "list_tasks",
        "delete_tasks",
        "delete_tasks_except",
        "list_memory",
        "recall_memory",
        "general",
    }
)

_INTENT_ALIASES = {
    "list_reminder": "list_reminders",
    "show_reminders": "list_reminders",
    "cancel_reminders": "delete_reminders",
    "delete_reminder": "delete_reminders",
    "cancel_all_reminders": "delete_reminders",
    "delete_except": "delete_reminders_except",
    "cancel_reminders_except": "delete_reminders_except",
    "delete_reminder_except": "delete_reminders_except",
    "cancel_tasks": "delete_tasks",
    "delete_task": "delete_tasks",
    "cancel_all_tasks": "delete_tasks",
    "delete_tasks_except": "delete_tasks_except",
    "cancel_tasks_except": "delete_tasks_except",
    "list_task": "list_tasks",
    "show_tasks": "list_tasks",
    "list_memories": "list_memory",
    "show_memory": "list_memory",
    "recall": "recall_memory",
    "chat": "general",
    "other": "general",
    # Creates are the coordinator's job (propose → confirm); the extractor
    # names them explicitly so a small model stops reading "create a task
    # to …" as list_tasks. The host never runs a store action for them.
    "create": "general",
    "create_task": "general",
    "create_reminder": "general",
    "add_task": "general",
    "add_reminder": "general",
    "remember": "general",
}

GENERAL_INTENT = "general"


@dataclass(frozen=True)
class StorePlan:
    intent: str = GENERAL_INTENT
    keep_title: str | None = None
    target_title: str | None = None
    query: str | None = None
    # YYYY-MM-DD in the user's timezone when the user scoped the question
    # to a day ("today", "tomorrow", "on the 20th"). The model resolves the
    # word to a date (it is given today's date); the host only validates
    # the format and filters by timestamp.
    local_date: str | None = None
    # Host-only: keep items due/firing today instead of a title substring.
    keep_today: bool = False

    @property
    def is_store(self) -> bool:
        return self.intent in STORE_INTENTS and self.intent != GENERAL_INTENT


GENERAL_PLAN = StorePlan()


def _extractor_prompt() -> str:
    return (PROMPTS_DIR / "store_extractor.md").read_text(encoding="utf-8").strip()


def _parse_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().strip("\"'").strip()
    if not text or text.lower() in {"null", "none", "n/a"}:
        return None
    return text


def parse_store_plan(content: str, *, user_text: str = "") -> StorePlan:
    """Parse extractor JSON. Host overlays except-keep from the utterance."""
    data = _parse_json_object(content)
    if data is None:
        return GENERAL_PLAN

    raw_intent = str(data.get("intent") or GENERAL_INTENT).strip().lower()
    raw_intent = raw_intent.replace("-", "_").replace(" ", "_")
    intent = _INTENT_ALIASES.get(raw_intent, raw_intent)
    if intent not in STORE_INTENTS:
        intent = GENERAL_INTENT

    keep = _clean_str(data.get("keep_title"))
    target = _clean_str(data.get("target_title"))
    query = _clean_str(data.get("query"))
    day = parse_local_date(_clean_str(data.get("local_date")))

    from state.store_intent_policy import overlay_delete_plan

    overlay = overlay_delete_plan(
        intent=intent,
        keep_title=keep,
        user_text=user_text,
    )
    intent = overlay.intent
    keep = overlay.keep_title
    keep_today = overlay.keep_today

    if intent in {"delete_reminders_except", "delete_tasks_except"} and not (
        keep or keep_today
    ):
        return StorePlan(intent=GENERAL_INTENT)

    return StorePlan(
        intent=intent,
        keep_title=keep,
        target_title=target,
        query=query,
        local_date=day.isoformat() if day is not None else None,
        keep_today=keep_today,
    )


def _today_line() -> str:
    """Factual clock for the extractor so "today" can become a date."""
    from tools.datetime_convert import get_current_datetime_payload
    from tools.task_tools import user_timezone

    clock = get_current_datetime_payload(user_timezone())
    local = clock["local"]
    weekday = datetime.fromisoformat(local).strftime("%A")
    return f"Today is {weekday} {local[:10]} ({clock['timezone']})."


def extract_store_intent(
    llm: LLMClient,
    user_text: str,
    *,
    model: str | None,
) -> StorePlan:
    """Call the extractor LLM. Invalid / failed JSON → general (no mutate)."""
    messages = [
        {"role": "system", "content": _extractor_prompt()},
        {"role": "user", "content": f"{_today_line()}\n\n{user_text}"},
    ]
    start = time.perf_counter()
    try:
        response = llm.chat(
            messages,
            tools=None,
            model=model,
            options={
                "temperature": EXTRACTOR_TEMPERATURE,
                "num_ctx": EXTRACTOR_CTX,
            },
            keep_alive=MODEL_KEEP_ALIVE,
            format="json",
        )
    except Exception as exc:
        print(f"[store:extractor] failed ({exc}); treating as general")
        return GENERAL_PLAN

    assistant = coerce_chat_message(
        getattr(response, "message", response),
        default_role="assistant",
    )
    plan = parse_store_plan(
        assistant.get("content") or "",
        user_text=user_text,
    )
    print(
        f"[store:extractor] intent={plan.intent} "
        f"keep={plan.keep_title!r} "
        + format_inference_stats(
            inference_stats(response),
            wall_seconds=time.perf_counter() - start,
        )
    )
    return plan
