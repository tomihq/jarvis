"""Persistent typed memory about the user, projects, and decisions."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from state.models import MemoryEntry, MemoryKind, MemoryScope


DEFAULT_ALWAYS_INJECT_LIMIT = 8
USER_SCOPE_CHAR_BUDGET = 2400
MEMORY_SCOPE_CHAR_BUDGET = 3600
LEARN_WITH_ME_THRESHOLD = 2


class LongTermMemory:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._entries: list[MemoryEntry] = []
        self._load()

    def remember(
        self,
        content: str,
        *,
        kind: MemoryKind,
        tags: list[str] | None = None,
        source: str = "unknown",
        always_inject: bool = False,
        scope: MemoryScope | None = None,
        theme: str = "",
        status: str = "current",
        superseded_by: str = "",
    ) -> MemoryEntry:
        resolved = scope or ("user" if kind == "preference" else "memory")
        now = datetime.now().astimezone().isoformat()
        theme_norm = (theme or "").strip().lower()
        status_norm = status if status in ("current", "past") else "current"
        entry = MemoryEntry(
            id=str(uuid.uuid4()),
            kind=kind,
            content=content.strip(),
            tags=list(tags or []),
            source=source,
            created_at=now,
            always_inject=always_inject,
            scope=resolved,
            theme=theme_norm,
            status=status_norm,
            updated_at=now if theme_norm else "",
            superseded_by=superseded_by or "",
        )
        with self._lock:
            self._entries.append(entry)
            self._save()
        return entry

    def list(
        self,
        *,
        kind: MemoryKind | None = None,
        tag: str | None = None,
        scope: MemoryScope | None = None,
    ) -> list[MemoryEntry]:
        with self._lock:
            out = list(self._entries)
        if kind is not None:
            out = [e for e in out if e.kind == kind]
        if scope is not None:
            out = [e for e in out if e.scope == scope]
        if tag is not None:
            needle = tag.lower()
            out = [
                e for e in out
                if needle in (t.lower() for t in e.tags)
            ]
        return out

    def recall(
        self,
        query: str,
        *,
        kind: MemoryKind | None = None,
        scope: MemoryScope | None = None,
        limit: int = 10,
    ) -> list[MemoryEntry]:
        """Substring match on content and tags. No embeddings."""
        q = query.strip().lower()
        if not q:
            return []

        scored: list[tuple[int, MemoryEntry]] = []
        for entry in self.list(kind=kind, scope=scope):
            hay = " ".join(
                [entry.content.lower(), *(t.lower() for t in entry.tags)]
            )
            if q not in hay:
                continue
            score = hay.count(q) * 10 - min(len(entry.content), 200) // 50
            scored.append((score, entry))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [e for _, e in scored[:limit]]

    def replace_substring(
        self,
        old: str,
        new: str,
        *,
        scope: MemoryScope | None = None,
    ) -> list[MemoryEntry]:
        """Replace substring in matching entries; returns updated rows."""
        needle = (old or "").strip()
        if not needle:
            return []
        updated: list[MemoryEntry] = []
        with self._lock:
            for entry in self._entries:
                if scope is not None and entry.scope != scope:
                    continue
                if needle not in entry.content:
                    continue
                entry.content = entry.content.replace(needle, new)
                updated.append(entry)
            if updated:
                self._save()
        return updated

    def remove_by_substring(
        self,
        substring: str,
        *,
        scope: MemoryScope | None = None,
    ) -> list[MemoryEntry]:
        """Delete entries whose content contains substring."""
        needle = (substring or "").strip().lower()
        if not needle:
            return []
        removed: list[MemoryEntry] = []
        with self._lock:
            keep: list[MemoryEntry] = []
            for entry in self._entries:
                if scope is not None and entry.scope != scope:
                    keep.append(entry)
                    continue
                if needle in entry.content.lower():
                    removed.append(entry)
                else:
                    keep.append(entry)
            if removed:
                self._entries = keep
                self._save()
        return removed

    def always_inject_context(
        self,
        *,
        limit: int = DEFAULT_ALWAYS_INJECT_LIMIT,
    ) -> str:
        with self._lock:
            entries = [e for e in self._entries if e.always_inject]
        if not entries:
            return ""

        # Prefer USER scope, then newest within each scope.
        user = sorted(
            [e for e in entries if e.scope == "user"],
            key=lambda e: e.created_at,
            reverse=True,
        )
        mem = sorted(
            [e for e in entries if e.scope != "user"],
            key=lambda e: e.created_at,
            reverse=True,
        )
        ordered = self._apply_char_budgets((user + mem)[:limit])

        lines = ["Persistent preferences / decisions:"]
        for entry in ordered:
            lines.append(
                f"- [{entry.scope}/{entry.kind}] {entry.content}"
            )
        return "\n".join(lines)

    def user_always_inject_count(self) -> int:
        with self._lock:
            return sum(
                1
                for e in self._entries
                if e.always_inject and e.scope == "user"
            )

    def learn_with_me_blurb(self) -> str:
        """Light nudge when USER memory is still thin (not personality.md)."""
        if self.user_always_inject_count() >= LEARN_WITH_ME_THRESHOLD:
            return ""
        return (
            "USER memory is still light. When the user states lasting "
            "preferences or corrections about how you should behave, "
            "offer to remember them with memory_remember(scope=user). "
            "If what to remember is unclear, ask first — never invent "
            "content. Personality tone lives in personality.md — do not "
            "confuse that file with USER memory entries."
        )

    def understanding_entries(self) -> list[MemoryEntry]:
        """Notes written as evolving personal/project understanding."""
        with self._lock:
            return [e for e in self._entries if (e.theme or "").strip()]

    def mark_past(self, entry_id: str, *, superseded_by: str = "") -> bool:
        """A newer decision or goal replaces this one. The row stays."""
        now = datetime.now().astimezone().isoformat()
        with self._lock:
            for entry in self._entries:
                if entry.id != entry_id:
                    continue
                entry.status = "past"
                entry.updated_at = now
                if superseded_by:
                    entry.superseded_by = superseded_by
                self._save()
                return True
        return False

    def get(self, entry_id: str) -> MemoryEntry | None:
        with self._lock:
            for entry in self._entries:
                if entry.id == entry_id:
                    return entry
        return None

    def delete(self, entry_id: str) -> bool:
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.id != entry_id]
            if len(self._entries) == before:
                return False
            self._save()
        return True

    def _apply_char_budgets(
        self,
        entries: list[MemoryEntry],
    ) -> list[MemoryEntry]:
        out: list[MemoryEntry] = []
        user_chars = 0
        mem_chars = 0
        for entry in entries:
            n = len(entry.content)
            if entry.scope == "user":
                if user_chars + n > USER_SCOPE_CHAR_BUDGET:
                    continue
                user_chars += n
            else:
                if mem_chars + n > MEMORY_SCOPE_CHAR_BUDGET:
                    continue
                mem_chars += n
            out.append(entry)
        return out

    def _load(self) -> None:
        if not self.path.exists():
            self._entries = []
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        items = raw.get("entries", raw if isinstance(raw, list) else [])
        self._entries = [MemoryEntry.from_dict(item) for item in items]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "entries": [e.to_dict() for e in self._entries],
        }
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
