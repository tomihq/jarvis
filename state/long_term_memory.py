"""Persistent typed memory about the user, projects, and decisions."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from state.models import MemoryEntry, MemoryKind


DEFAULT_ALWAYS_INJECT_LIMIT = 8


class LongTermMemory:
    def __init__(self, path: Path):
        self.path = path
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
    ) -> MemoryEntry:
        now = datetime.now().astimezone().isoformat()
        entry = MemoryEntry(
            id=str(uuid.uuid4()),
            kind=kind,
            content=content.strip(),
            tags=list(tags or []),
            source=source,
            created_at=now,
            always_inject=always_inject,
        )
        self._entries.append(entry)
        self._save()
        return entry

    def list(
        self,
        *,
        kind: MemoryKind | None = None,
        tag: str | None = None,
    ) -> list[MemoryEntry]:
        out = list(self._entries)
        if kind is not None:
            out = [e for e in out if e.kind == kind]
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
        limit: int = 10,
    ) -> list[MemoryEntry]:
        """Substring match on content and tags. No embeddings."""
        q = query.strip().lower()
        if not q:
            return []

        scored: list[tuple[int, MemoryEntry]] = []
        for entry in self.list(kind=kind):
            hay = " ".join(
                [entry.content.lower(), * (t.lower() for t in entry.tags)]
            )
            if q not in hay:
                continue
            # Prefer denser / shorter matches slightly via length penalty.
            score = hay.count(q) * 10 - min(len(entry.content), 200) // 50
            scored.append((score, entry))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [e for _, e in scored[:limit]]

    def always_inject_context(
        self,
        *,
        limit: int = DEFAULT_ALWAYS_INJECT_LIMIT,
    ) -> str:
        entries = [e for e in self._entries if e.always_inject]
        if not entries:
            return ""

        # Newest first, then cap.
        entries = sorted(
            entries,
            key=lambda e: e.created_at,
            reverse=True,
        )[:limit]

        lines = ["Persistent preferences / decisions:"]
        for entry in entries:
            lines.append(
                f"- [{entry.kind}] {entry.content}"
            )
        return "\n".join(lines)

    def get(self, entry_id: str) -> MemoryEntry | None:
        for entry in self._entries:
            if entry.id == entry_id:
                return entry
        return None

    def delete(self, entry_id: str) -> bool:
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.id != entry_id]
        if len(self._entries) == before:
            return False
        self._save()
        return True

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
