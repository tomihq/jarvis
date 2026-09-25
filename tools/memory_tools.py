"""Agent-facing tools over LongTermMemory. The store is Jarvis-owned."""

from __future__ import annotations

from state.long_term_memory import LongTermMemory
from state.models import MemoryKind

_ltm: LongTermMemory | None = None
_default_source: str = "general"


def bind(long_term: LongTermMemory, source: str = "general") -> None:
    global _ltm, _default_source
    _ltm = long_term
    _default_source = source


def _store() -> LongTermMemory:
    if _ltm is None:
        raise RuntimeError("Long-term memory is not bound")
    return _ltm


def memory_remember(
    content: str,
    kind: str = "fact",
    tags: str | None = None,
    always_inject: bool = False,
) -> dict:
    """
    Persist a lasting preference, decision, fact, or project note.

    Use only when the user asks to remember something durable, or clearly
    states a lasting preference / project decision. Do NOT dump ordinary
    chat into long-term memory.

    Args:
        content: What to remember.
        kind: One of preference, decision, fact, project.
        tags: Optional comma-separated tags (e.g. "jarvis,security").
        always_inject: If true, include this in every agent system prompt.
    """
    kind_norm = kind.strip().lower()
    allowed: tuple[MemoryKind, ...] = (
        "preference",
        "decision",
        "fact",
        "project",
    )
    if kind_norm not in allowed:
        return {
            "ok": False,
            "error": f"kind must be one of {allowed}",
        }

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]

    entry = _store().remember(
        content,
        kind=kind_norm,  # type: ignore[arg-type]
        tags=tag_list,
        source=_default_source,
        always_inject=always_inject,
    )
    return {"ok": True, "entry": entry.to_dict()}


def memory_list(
    kind: str | None = None,
    tag: str | None = None,
) -> dict:
    """
    List long-term memory entries, optionally filtered by kind or tag.

    Args:
        kind: Optional preference | decision | fact | project.
        tag: Optional single tag filter.
    """
    kind_norm = kind.strip().lower() if kind else None
    if kind_norm is not None:
        allowed = {"preference", "decision", "fact", "project"}
        if kind_norm not in allowed:
            return {
                "ok": False,
                "error": f"kind must be one of {sorted(allowed)}",
            }

    entries = _store().list(
        kind=kind_norm,  # type: ignore[arg-type]
        tag=tag,
    )
    return {
        "ok": True,
        "count": len(entries),
        "entries": [e.to_dict() for e in entries],
    }


def memory_recall(
    query: str,
    kind: str | None = None,
) -> dict:
    """
    Search long-term memory by substring in content/tags.

    Args:
        query: Text to search for.
        kind: Optional kind filter.
    """
    kind_norm = kind.strip().lower() if kind else None
    if kind_norm is not None:
        allowed = {"preference", "decision", "fact", "project"}
        if kind_norm not in allowed:
            return {
                "ok": False,
                "error": f"kind must be one of {sorted(allowed)}",
            }

    entries = _store().recall(
        query,
        kind=kind_norm,  # type: ignore[arg-type]
    )
    return {
        "ok": True,
        "count": len(entries),
        "entries": [e.to_dict() for e in entries],
    }
