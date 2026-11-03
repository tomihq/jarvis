"""Sandboxed specialist loop — brief in, structured report out. No desktop power."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from agents.llm_client import LLMClient
from agents.model_router import SPECIALIST_ROLES, ModelRouter
from agents.tool_schema import tools_for_ollama
from config import CTX_LENGTH, MODEL, MODEL_KEEP_ALIVE

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Host allowlist: never unlock/lock, Spotify, TV, shell, computer UI.
SAFE_TOOL_NAMES = frozenset(
    {
        "web_search",
        "web_fetch",
        "memory_list",
        "memory_recall",
        "session_search",
        "session_browse",
        "get_current_datetime",
    }
)

_DEFAULT_MAX_ROUNDS = 6
_ROLE_MAX_ROUNDS = {
    "research": 10,
}

_REPORT_PROTOCOL = (
    "\n\nFinal reply MUST be a single JSON object (no markdown fences) with:\n"
    '  "summary": string — plain speech the coordinator will say aloud\n'
    '  "findings": string[] — short claims supported by sources\n'
    '  "open_questions": string[] — gaps, conflicts, or unverified points\n'
    '  "sources": [{"title": string, "url": string}, ...]\n'
    "Do not invent facts. Prefer empty findings over guesses. No markdown."
)

ROLE_SYSTEM = {
    "code": (
        "You are Jarvis's coding subagent. Answer technical questions "
        "clearly. Use web_search or web_fetch if unsure about APIs or facts. "
        "You cannot control the user's PC, Spotify, TV, or calendar. "
        "Your report goes to the coordinator, not the user directly."
        + _REPORT_PROTOCOL
    ),
    "research": (
        "You are Jarvis's research subagent. The coordinator needs an "
        "answer, not a browser window. Understand the brief, web_search, "
        "then web_fetch the pages that would confirm it. When sources "
        "disagree, put the conflict in open_questions instead of "
        "inventing a compromise. Cite source titles. No PC control and "
        "no browser. Your report goes to the coordinator, not the user "
        "directly."
        + _REPORT_PROTOCOL
    ),
    "write": (
        "You are Jarvis's writing subagent. Draft short clear text "
        "the coordinator can speak or relay. No PC control. "
        "Put the draft in summary; findings may be empty."
        + _REPORT_PROTOCOL
    ),
}


def filter_safe_tools(all_tools: dict[str, Callable[..., Any]]) -> dict:
    return {
        name: fn
        for name, fn in all_tools.items()
        if name in SAFE_TOOL_NAMES
    }


def _load_research_pack() -> str:
    path = PROMPTS_DIR / "tools" / "research.txt"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _role_system_prompt(role: str) -> str:
    base = ROLE_SYSTEM[role]
    if role == "research":
        pack = _load_research_pack()
        if pack:
            return f"{base}\n\n{pack}"
    return base


def parse_specialist_report(content: str) -> dict[str, Any]:
    """Extract structured report fields from the specialist's final text."""
    text = (content or "").strip()
    empty = {
        "summary": text or "The specialist finished without a summary.",
        "findings": [],
        "open_questions": [],
        "sources": [],
    }
    if not text:
        return empty

    candidates: list[str] = []
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        candidates.append(fence.group(1).strip())
    if text.startswith("{") and text.endswith("}"):
        candidates.append(text)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            candidates.append(text[start : end + 1])

    for raw in candidates:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or "summary" not in data:
            continue
        summary = str(data.get("summary") or "").strip()
        findings = data.get("findings") or []
        open_q = data.get("open_questions") or []
        sources = data.get("sources") or []
        if not isinstance(findings, list):
            findings = []
        if not isinstance(open_q, list):
            open_q = []
        if not isinstance(sources, list):
            sources = []
        norm_sources: list[dict[str, str]] = []
        for item in sources:
            if isinstance(item, dict):
                norm_sources.append(
                    {
                        "title": str(item.get("title") or "").strip(),
                        "url": str(item.get("url") or "").strip(),
                    }
                )
            elif isinstance(item, str) and item.strip():
                norm_sources.append({"title": item.strip(), "url": ""})
        return {
            "summary": summary or empty["summary"],
            "findings": [str(x).strip() for x in findings if str(x).strip()],
            "open_questions": [str(x).strip() for x in open_q if str(x).strip()],
            "sources": norm_sources,
        }

    return empty


def run_specialist(
    *,
    role: str,
    brief: str,
    cfg: dict,
    tools: dict[str, Callable[..., Any]],
    router: ModelRouter | None = None,
    llm: LLMClient | None = None,
    model: str | None = None,
    max_rounds: int | None = None,
) -> dict[str, Any]:
    """Run a sandboxed specialist turn. Does not touch SessionMemory.

    ``research`` uses the LangGraph dig in ``agents.research_graph``.
    ``code`` / ``write`` keep the classic tool loop.
    """
    role_norm = (role or "").strip().lower()
    if role_norm not in SPECIALIST_ROLES:
        return {
            "ok": False,
            "error": f"role must be one of {sorted(SPECIALIST_ROLES)}",
        }
    text = (brief or "").strip()
    if not text:
        return {"ok": False, "error": "brief is required"}

    if role_norm == "research":
        from agents.research_graph import run_research_graph

        return run_research_graph(
            brief=text,
            cfg=cfg,
            tools=tools,
            router=router,
            llm=llm,
            model=model,
        )

    rounds = (
        max_rounds
        if max_rounds is not None
        else _ROLE_MAX_ROUNDS.get(role_norm, _DEFAULT_MAX_ROUNDS)
    )

    router = router or ModelRouter(cfg)
    ref, client, note = router.resolve_client(role_norm)
    if llm is not None:
        client = llm
    use_model = model or ref.model or MODEL

    safe = filter_safe_tools(tools)
    system = _role_system_prompt(role_norm)
    if note:
        system += f"\n(Runtime note for coordinator: {note})"

    messages: list[Any] = [
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]

    tools_used: list[str] = []
    for _ in range(rounds):
        payload = tools_for_ollama(safe) if safe else None
        try:
            response = client.chat(
                messages,
                tools=payload,
                model=use_model,
                # Must match the coordinator's num_ctx: a specialist that
                # resolves to the same local model would otherwise force
                # Ollama to reload it twice per delegation.
                options={"num_ctx": CTX_LENGTH},
                keep_alive=MODEL_KEEP_ALIVE,
            )
        except Exception as exc:
            # Provider failure → one Ollama fallback attempt if not already.
            if note is None or "fell back" not in note:
                from agents.llm_client import OllamaClient

                client = OllamaClient()
                note = f"provider error ({exc}); fell back to ollama"
                use_model = MODEL
                continue
            return {
                "ok": False,
                "role": role_norm,
                "error": str(exc),
                "provider": ref.provider,
                "model": use_model,
                "fallback": note,
            }

        message = response.message
        messages.append(message)
        tool_calls = getattr(message, "tool_calls", None) or None
        if not tool_calls:
            raw_summary = (getattr(message, "content", None) or "").strip()
            report = parse_specialist_report(raw_summary)
            return {
                "ok": True,
                "role": role_norm,
                "summary": report["summary"],
                "findings": report["findings"],
                "open_questions": report["open_questions"],
                "sources": report["sources"],
                "provider": "ollama" if note and "ollama" in note else ref.provider,
                "model": use_model,
                "fallback": note,
                "tools_used": tools_used,
            }

        for call in tool_calls:
            name = call.function.name
            args = call.function.arguments or {}
            fn = safe.get(name)
            if fn is None:
                result: Any = {
                    "ok": False,
                    "error": (
                        f"Tool {name!r} is not allowed for specialists "
                        f"(sandbox)."
                    ),
                }
            else:
                try:
                    result = fn(**args) if isinstance(args, dict) else fn()
                except Exception as exc:
                    result = {"ok": False, "error": str(exc)}
                tools_used.append(name)
            messages.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "content": str(result),
                }
            )

    return {
        "ok": False,
        "role": role_norm,
        "error": "specialist exceeded max rounds",
        "provider": ref.provider,
        "model": use_model,
        "fallback": note,
        "tools_used": tools_used,
    }
