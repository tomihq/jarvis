"""Sandboxed specialist loop — brief in, summary out. No desktop power."""

from __future__ import annotations

from typing import Any, Callable

from agents.llm_client import LLMClient
from agents.model_router import SPECIALIST_ROLES, ModelRouter
from agents.tool_schema import tools_for_ollama
from config import CTX_LENGTH, MODEL, MODEL_KEEP_ALIVE

# Host allowlist: never unlock/lock, Spotify, TV, shell, computer UI.
SAFE_TOOL_NAMES = frozenset(
    {
        "web_search",
        "memory_list",
        "memory_recall",
        "session_search",
        "session_browse",
        "get_current_datetime",
    }
)

ROLE_SYSTEM = {
    "code": (
        "You are Jarvis's coding specialist. Answer technical questions "
        "clearly. Use web_search if unsure about APIs or facts. "
        "You cannot control the user's PC, Spotify, TV, or calendar. "
        "Return a concise summary the coordinator can speak aloud — "
        "no markdown."
    ),
    "research": (
        "You are Jarvis's research specialist. Look things up with "
        "web_search before asserting facts. Cite source titles from "
        "snippets. No PC control. Concise spoken-friendly summary."
    ),
    "write": (
        "You are Jarvis's writing specialist. Draft short clear text "
        "the coordinator can speak or relay. No PC control. "
        "No markdown in the final summary."
    ),
}


def filter_safe_tools(all_tools: dict[str, Callable[..., Any]]) -> dict:
    return {
        name: fn
        for name, fn in all_tools.items()
        if name in SAFE_TOOL_NAMES
    }


def run_specialist(
    *,
    role: str,
    brief: str,
    cfg: dict,
    tools: dict[str, Callable[..., Any]],
    router: ModelRouter | None = None,
    llm: LLMClient | None = None,
    model: str | None = None,
    max_rounds: int = 6,
) -> dict[str, Any]:
    """Run a sandboxed specialist turn. Does not touch SessionMemory."""
    role_norm = (role or "").strip().lower()
    if role_norm not in SPECIALIST_ROLES:
        return {
            "ok": False,
            "error": f"role must be one of {sorted(SPECIALIST_ROLES)}",
        }
    text = (brief or "").strip()
    if not text:
        return {"ok": False, "error": "brief is required"}

    router = router or ModelRouter(cfg)
    ref, client, note = router.resolve_client(role_norm)
    if llm is not None:
        client = llm
    use_model = model or ref.model or MODEL

    safe = filter_safe_tools(tools)
    system = ROLE_SYSTEM[role_norm]
    if note:
        system += f"\n(Runtime note for coordinator: {note})"

    messages: list[Any] = [
        {"role": "system", "content": system},
        {"role": "user", "content": text},
    ]

    tools_used: list[str] = []
    for _ in range(max_rounds):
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
            summary = (getattr(message, "content", None) or "").strip()
            if not summary:
                summary = "The specialist finished without a summary."
            return {
                "ok": True,
                "role": role_norm,
                "summary": summary,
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
