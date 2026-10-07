"""Agent tools over SessionHistoryStore — zero LLM, FTS/LIKE only."""

from __future__ import annotations

from state.session_history import SessionHistoryStore

_store: SessionHistoryStore | None = None


def bind(history: SessionHistoryStore) -> None:
    global _store
    _store = history


def _history() -> SessionHistoryStore:
    if _store is None:
        raise RuntimeError("Session history store is not bound")
    return _store


def session_search(query: str, limit: int = 10) -> dict:
    """
    Search past conversation turns (this profile) by keyword.

    Use when the user asks what you talked about earlier, or to recall
    something that is no longer in the short live session window.
    Does not call an LLM — returns raw matching turns.

    Args:
        query: Words or phrase to find in past messages.
        limit: Max hits (default 10).
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "query is required"}
    try:
        lim = max(1, min(int(limit), 50))
    except (TypeError, ValueError):
        lim = 10
    hits = _history().search(q, limit=lim)
    return {
        "ok": True,
        "count": len(hits),
        "hits": hits,
    }


def session_browse(limit: int = 10, offset: int = 0) -> dict:
    """
    List recent conversation turns chronologically (newest first).

    Args:
        limit: Max turns to return.
        offset: Skip this many newest turns.
    """
    try:
        lim = max(1, min(int(limit), 50))
    except (TypeError, ValueError):
        lim = 10
    try:
        off = max(0, int(offset))
    except (TypeError, ValueError):
        off = 0
    rows = _history().browse(limit=lim, offset=off)
    return {
        "ok": True,
        "count": len(rows),
        "turns": rows,
    }
