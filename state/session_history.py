"""Durable session transcript search via SQLite FTS5.

Zero LLM — substring/FTS only. Live SessionMemory stays at MAX_MESSAGES=6;
this store is for on-demand recall via session_search.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SessionHistoryStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                    content,
                    content='turns',
                    content_rowid='id'
                );
                CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
                    INSERT INTO turns_fts(rowid, content)
                    VALUES (new.id, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
                    INSERT INTO turns_fts(turns_fts, rowid, content)
                    VALUES ('delete', old.id, old.content);
                END;
                """
            )
            self._conn.commit()

    def append(self, role: str, text: str) -> tuple[int, str] | None:
        content = (text or "").strip()
        if not content:
            return None
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO turns (role, content, created_at) VALUES (?, ?, ?)",
                (role, content, now),
            )
            self._conn.commit()
            return int(cur.lastrowid), now

    def turns_after(
        self,
        after_id: int,
        *,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Oldest-first turns with id greater than after_id."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, role, content, created_at
                FROM turns
                WHERE id > ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (int(after_id), int(limit)),
            ).fetchall()
            return [dict(row) for row in rows]

    def replace_latest_content(self, role: str, old: str, new: str) -> None:
        """Drop unspoken text from search. The feed and the index stay aligned."""
        previous = (old or "").strip()
        if not previous:
            return
        updated = (new or "").strip()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id FROM turns
                WHERE role = ? AND content = ?
                ORDER BY id DESC LIMIT 1
                """,
                (role, previous),
            ).fetchone()
            if row is None:
                return
            self._conn.execute("DELETE FROM turns WHERE id = ?", (row["id"],))
            if updated:
                now = datetime.now(timezone.utc).isoformat()
                self._conn.execute(
                    "INSERT INTO turns (role, content, created_at) VALUES (?, ?, ?)",
                    (role, updated, now),
                )
            self._conn.commit()

    def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        # Escape FTS5 special chars lightly: quote the whole query as a phrase
        # when it has spaces; otherwise use prefix-friendly bare token.
        if " " in q:
            fts_q = '"' + q.replace('"', '""') + '"'
        else:
            fts_q = q.replace('"', '""')
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT t.id, t.role, t.content, t.created_at
                    FROM turns_fts f
                    JOIN turns t ON t.id = f.rowid
                    WHERE turns_fts MATCH ?
                    ORDER BY t.id DESC
                    LIMIT ?
                    """,
                    (fts_q, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                # Fallback: LIKE if FTS query is invalid.
                rows = self._conn.execute(
                    """
                    SELECT id, role, content, created_at
                    FROM turns
                    WHERE content LIKE ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (f"%{q}%", limit),
                ).fetchall()
            return [dict(r) for r in rows]

    def browse(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, role, content, created_at
                FROM turns
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
