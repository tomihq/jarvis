"""Agent-facing tools over LongTermMemory. The store is Jarvis-owned."""

from __future__ import annotations

import re

from state.long_term_memory import LongTermMemory
from state.memory_write_policy import (
    CODE_INCOMPLETE,
    MemoryWriteCandidate,
    authorize_memory_write,
)
from state.models import MemoryKind, MemoryScope
from state.understanding import best_supersede_candidate
from state.understanding_policy import authorize_understanding_note
from tools.turn_context import (
    clear_turn_user_text,
    set_turn_user_text,
    turn_user_text,
)

_ltm: LongTermMemory | None = None
_default_source: str = "general"

_KINDS: tuple[MemoryKind, ...] = (
    "preference",
    "decision",
    "fact",
    "project",
)
_SCOPES: tuple[MemoryScope, ...] = ("user", "memory")

# Meta / filler content invented when the user said "remember something"
# without saying what — never persist these. Includes stringified nulls
# (live failure: model passed content="None") and the whole vague ask
# used as content (live: "Jarvis, I need you to remember something").
_PLACEHOLDER_CONTENT = re.compile(
    r"""(?ix)^
    (
        none|null|undefined|nil|nan|n/?a
        |
        this|that|it
        |
        something
        (
            \s+to\s+remember
            | \s+for\s+(me|you|later|tomorrow)
            | \s+important
        )?
        |
        (a|the|some)\s+(thing|note|fact|memory|preference|detail|item)
        (\s+to\s+remember)?
        (\s+for\s+(me|you))?
        |
        (please\s+)?remember(\s+(this|that|something|it))?
        |
        (user|they|he|she)\s+(asked|wants|said|told).{0,80}remember.{0,40}
        |
        (algo|una\s+cosa|un\s+dato)
        (
            \s+(para|que)\s+recordar
            | \s+para\s+m[ií]
            | \s+importante
        )?
        |
        (por\s+favor\s+)?record[aá](\s+(esto|eso|algo))?
    )
    \.?$
    """,
)

# Whole utterance is remember-intent with no payload ("I need you to
# remember something"). Same shape as user-side vague detection — if the
# model tries to store that utterance as content, reject it.
_VAGUE_REMEMBER_UTTERANCE = re.compile(
    r"^\s*"
    r"(?:"
    # EN
    r"(?:hey\s+|hi\s+|hello\s+|ok\s+|okay\s+|jarvis[,:]?\s+)*"
    r"(?:"
    r"(?:i\s+)?(?:need|want|have)\s+(?:you\s+)?to\s+"
    r"|(?:can|could|would)\s+you\s+"
    r"|(?:please\s+)?"
    r")?"
    r"(?:remember|store|save|memorize)\s+"
    r"(?:something|anything|this|that|it|"
    r"a\s+(?:note|thing|fact|memory))"
    r"(?:\s+for\s+me)?"
    r"|"
    # ES
    r"(?:che\s+|ey\s+|hola\s+|ok\s+|jarvis[,:]?\s+)*"
    r"(?:"
    r"necesito\s+que\s+(?:me\s+)?"
    r"|quiero\s+que\s+(?:me\s+)?"
    r"|(?:por\s+favor\s+)?"
    r")?"
    r"(?:recuerdes|record[aá]s?|guarda(?:s|r)?|acordate)\s+"
    r"(?:algo|esto|eso|una\s+cosa)"
    r"(?:\s+para\s+m[ií])?"
    r")"
    r"\s*[.!?]*\s*$",
    re.IGNORECASE | re.DOTALL,
)

_ASK_WHAT_ERROR = (
    "content is missing or is only a placeholder — ask the user "
    "what to remember before calling memory_remember. Do not invent "
    "filler like 'something to remember' / 'algo para recordar', and "
    "do not store the user's remember-intent utterance as content."
)


def is_vague_remember_utterance(text: str | None) -> bool:
    """True when text is remember-intent with no concrete payload."""
    value = (text or "").strip()
    if not value:
        return False
    return bool(_VAGUE_REMEMBER_UTTERANCE.search(value))


def memory_content_incomplete(content: str | None) -> bool:
    """True when content is empty, placeholder, or intent-without-payload."""
    text = (content or "").strip()
    if not text:
        return True
    if _PLACEHOLDER_CONTENT.match(text):
        return True
    return is_vague_remember_utterance(text)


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


def memory_remember(
    content: str,
    kind: str = "fact",
    tags: str | None = None,
    always_inject: bool = False,
    scope: str | None = None,
) -> dict:
    """
    Persist a lasting preference, decision, fact, or project note.

    Use only when the user gave concrete content to store (a preference,
    fact, decision, or project note). If they only said "remember
    something" without saying WHAT, ask first — never invent fillers
    like "something to remember". Do NOT dump ordinary chat into
    long-term memory. The host rejects writes without a persistence
    signal in the user utterance.

    Args:
        content: Concrete thing to remember (required; not a placeholder).
        kind: One of preference, decision, fact, project.
        tags: Optional comma-separated tags (e.g. "jarvis,security").
        always_inject: If true, include this in every agent system prompt.
        scope: user (about the person / how to behave) or memory (projects,
            facts, decisions). Defaults: preference→user, else→memory.
    """
    kind_res = _norm_kind(kind)
    if isinstance(kind_res, dict):
        return kind_res
    if kind_res is None:
        return {
            "ok": False,
            "error": f"kind must be one of {_KINDS}",
            "code": CODE_INCOMPLETE,
        }

    scope_res = _norm_scope(scope)
    if isinstance(scope_res, dict):
        return scope_res

    content_text = (content or "").strip()
    decision = authorize_memory_write(
        MemoryWriteCandidate(
            content=content_text,
            kind=kind_res,
            scope=scope_res,
            always_inject=bool(always_inject),
            user_text=turn_user_text(),
        )
    )
    if not decision.ok:
        return {
            "ok": False,
            "error": decision.error or _ASK_WHAT_ERROR,
            "code": decision.code,
        }

    tag_list = [
        t.strip()
        for t in (tags or "").split(",")
        if t.strip()
    ]

    entry = _store().remember(
        content_text,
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


_THEME_KIND: dict[str, tuple[MemoryKind, MemoryScope]] = {
    "decision": ("decision", "memory"),
    "goal": ("preference", "user"),
    "project": ("project", "memory"),
    "experience": ("fact", "memory"),
    "ambition": ("preference", "user"),
    "identity": ("preference", "user"),
    "pattern": ("fact", "user"),
    "milestone": ("fact", "memory"),
}


def understanding_note(
    content: str,
    theme: str,
    supersedes_id: str | None = None,
) -> dict:
    """
    Record one lasting decision, goal, project lesson, ambition, identity,
    recurring pattern, or milestone in the user's own terms.

    Call this when the turn establishes something that should still matter
    later. Do not call it for commands, jokes, questions, or a single day's
    mood. Do not announce that you stored it. Explicit "remember this"
    still uses memory_remember. If they are dropping a current decision or
    goal, pass supersedes_id when you know it; otherwise the host may
    retire a nearly identical current note.

    Args:
        content: One short sentence grounded in what they just said.
        theme: decision, goal, project, experience, ambition, identity,
            pattern, or milestone.
        supersedes_id: Optional id of the note this replaces.
    """
    text = (content or "").strip()
    theme_norm = (theme or "").strip().lower()
    decision = authorize_understanding_note(
        text,
        theme_norm,
        turn_user_text(),
    )
    if not decision.ok:
        return {
            "ok": False,
            "error": decision.error,
            "code": decision.code,
        }

    kind, scope = _THEME_KIND[theme_norm]
    store = _store()
    superseded: list[str] = []
    explicit = (supersedes_id or "").strip()
    if explicit and store.mark_past(explicit):
        superseded.append(explicit)
    elif not explicit:
        prior = best_supersede_candidate(
            text,
            theme_norm,
            store.understanding_entries(),
        )
        if prior is not None and store.mark_past(prior.id):
            superseded.append(prior.id)

    entry = store.remember(
        text,
        kind=kind,
        tags=[f"understanding:{theme_norm}"],
        source=_default_source,
        always_inject=False,
        scope=scope,
        theme=theme_norm,
        status="current",
    )
    for old_id in superseded:
        store.mark_past(old_id, superseded_by=entry.id)
    return {
        "ok": True,
        "entry": entry.to_dict(),
        "superseded": superseded,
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
