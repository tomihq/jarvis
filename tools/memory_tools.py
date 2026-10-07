"""Agent-facing tools over LongTermMemory. The store is Jarvis-owned."""

from __future__ import annotations

from state.long_term_memory import LongTermMemory
from state.models import MemoryKind, MemoryScope

_ltm: LongTermMemory | None = None
_default_source: str = "general"

_KINDS: tuple[MemoryKind, ...] = (
    "preference",
    "decision",
    "fact",
    "project",
)
_SCOPES: tuple[MemoryScope, ...] = ("user", "memory")


def bind(long_term: LongTermMemory, source: str = "general") -> None:
    global _ltm, _default_source
    _ltm = long_term
    _default_source = source


def _store() -> LongTermMemory:
    if _ltm is None:
        raise RuntimeError("Long-term memory is not bound")
    return _ltm


def _norm_kind(kind: str | None) -> MemoryKind | None | dict:
    if kind is None or not str(kind).strip():
        return None
    kind_norm = kind.strip().lower()
    if kind_norm not in _KINDS:
        return {"ok": False, "error": f"kind must be one of {_KINDS}"}
    return kind_norm  # type: ignore[return-value]


def _norm_scope(scope: str | None) -> MemoryScope | None | dict:
    if scope is None or not str(scope).strip():
        return None
    scope_norm = scope.strip().lower()
    if scope_norm not in _SCOPES:
        return {"ok": False, "error": f"scope must be one of {_SCOPES}"}
    return scope_norm  # type: ignore[return-value]


def _norm_content(content: str | None) -> str | dict:
    """Require non-empty user-supplied substance; empty writes are rejected."""
    text = (content or "").strip()
    if not text:
        return {
            "ok": False,
            "error": (
                "content is required — ask the user what to remember "
                "before calling memory_remember"
            ),
        }
    return text


def memory_remember(
    content: str,
    kind: str = "fact",
    tags: str | None = None,
    always_inject: bool = False,
    scope: str | None = None,
) -> dict:
    """
    Persist a lasting preference, decision, fact, or project note.

    Use only when the user asks to remember something durable, or clearly
    states a lasting preference / project decision. If they did not say
    WHAT to remember, ask first — do not invent content. Do NOT dump
    ordinary chat into long-term memory.

    Args:
        content: Concrete thing to remember (required, non-empty).
        kind: One of preference, decision, fact, project.
        tags: Optional comma-separated tags (e.g. "jarvis,security").
        always_inject: If true, include this in every agent system prompt.
        scope: user (about the person / how to behave) or memory (projects,
            facts, decisions). Defaults: preference→user, else→memory.
    """
    content_res = _norm_content(content)
    if isinstance(content_res, dict):
        return content_res

    kind_res = _norm_kind(kind)
    if isinstance(kind_res, dict):
        return kind_res
    if kind_res is None:
        return {"ok": False, "error": f"kind must be one of {_KINDS}"}

    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]

    entry = _store().remember(
        content_res,
        kind=kind_res,
        tags=tag_list,
        source=_default_source,
        always_inject=always_inject,
        scope=scope_res,
    )
    return {"ok": True, "entry": entry.to_dict()}


def memory_list(
    kind: str | None = None,
    tag: str | None = None,
    scope: str | None = None,
) -> dict:
    """
    List long-term memory entries, optionally filtered by kind, tag, or scope.

    Args:
        kind: Optional preference | decision | fact | project.
        tag: Optional single tag filter.
        scope: Optional user | memory.
    """
    kind_res = _norm_kind(kind)
    if isinstance(kind_res, dict):
        return kind_res
    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res

    entries = _store().list(
        kind=kind_res,
        tag=tag,
        scope=scope_res,
    )
    return {
        "ok": True,
        "count": len(entries),
        "entries": [e.to_dict() for e in entries],
    }


def memory_recall(
    query: str,
    kind: str | None = None,
    scope: str | None = None,
) -> dict:
    """
    Search long-term memory by substring in content/tags.

    Args:
        query: Text to search for.
        kind: Optional kind filter.
        scope: Optional user | memory.
    """
    kind_res = _norm_kind(kind)
    if isinstance(kind_res, dict):
        return kind_res
    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res

    entries = _store().recall(
        query,
        kind=kind_res,
        scope=scope_res,
    )
    return {
        "ok": True,
        "count": len(entries),
        "entries": [e.to_dict() for e in entries],
    }


def memory_replace(
    old: str,
    new: str,
    scope: str | None = None,
) -> dict:
    """
    Replace a substring across matching memory entries (corrections).

    Args:
        old: Substring to find.
        new: Replacement text.
        scope: Optional user | memory filter.
    """
    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res
    updated = _store().replace_substring(old, new, scope=scope_res)
    return {
        "ok": True,
        "count": len(updated),
        "entries": [e.to_dict() for e in updated],
    }


def memory_remove(
    substring: str,
    scope: str | None = None,
) -> dict:
    """
    Remove memory entries whose content contains substring.

    Args:
        substring: Text that must appear in content.
        scope: Optional user | memory filter.
    """
    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res
    removed = _store().remove_by_substring(substring, scope=scope_res)
    return {
        "ok": True,
        "count": len(removed),
        "entries": [e.to_dict() for e in removed],
    }
