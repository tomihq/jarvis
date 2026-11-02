"""Episodic index over real session turns.

Stores what was actually said, with a date. Vectors are filled a few at
a time on retrieval so startup does not encode the whole history. The
encoder is the shared MiniLM model when it loads, otherwise a stable
hash fallback. Nothing here is an LLM summary.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from state.session_history import SessionHistoryStore
from state.understanding import encode_matrix, resolve_encoder
from state.understanding_policy import is_substantive_utterance


BACKFILL_LIMIT = 20
_SNIPPET_SIDE = 500


@dataclass(frozen=True)
class EpisodeHit:
    created_at: str
    snippet: str
    score: float


def _snippet(created_at: str, user: str, assistant: str) -> str:
    day = (created_at or "")[:10] or "undated"
    user_text = (user or "").strip()[:_SNIPPET_SIDE]
    assistant_text = (assistant or "").strip()[:_SNIPPET_SIDE]
    return (
        f"[{day}] User: {user_text}\n"
        f"Assistant: {assistant_text}"
    )


def _pack(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).reshape(-1).tobytes()


def _unpack(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32).astype(np.float32, copy=True)


class EpisodeIndex:
    def __init__(
        self,
        path: Path,
        history: SessionHistoryStore | None = None,
        encoder=None,
    ):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._history = history
        self._encoder = encoder
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._pending_user: tuple[int, str, str] | None = None
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS episodes (
                    turn_id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    snippet TEXT NOT NULL,
                    embed_text TEXT NOT NULL DEFAULT '',
                    vector BLOB,
                    encoder TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS episode_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def observe(
        self,
        turn_id: int,
        role: str,
        text: str,
        created_at: str,
    ) -> None:
        """Pair a substantive user turn with the assistant reply that followed."""
        if role == "user":
            self._pending_user = (turn_id, text, created_at)
            return
        if role != "assistant" or self._pending_user is None:
            return
        user_id, user_text, user_at = self._pending_user
        self._pending_user = None
        if not is_substantive_utterance(user_text):
            return
        self._insert(
            user_id,
            user_at,
            _snippet(user_at, user_text, text),
            user_text,
        )

    def revise_latest_assistant(self, previous: str, kept: str) -> None:
        """Keep the episode aligned when a reply is interrupted."""
        previous_text = (previous or "").strip()
        if not previous_text:
            return
        kept_text = (kept or "").strip()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT turn_id, snippet FROM episodes
                ORDER BY turn_id DESC LIMIT 1
                """
            ).fetchone()
            if row is None or previous_text not in (row["snippet"] or ""):
                return
            if not kept_text:
                self._conn.execute(
                    "DELETE FROM episodes WHERE turn_id = ?",
                    (row["turn_id"],),
                )
            else:
                snippet = row["snippet"].replace(previous_text, kept_text, 1)
                self._conn.execute(
                    """
                    UPDATE episodes
                    SET snippet = ?, vector = NULL, encoder = ''
                    WHERE turn_id = ?
                    """,
                    (snippet, row["turn_id"]),
                )
            self._conn.commit()

    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        threshold: float = 0.40,
    ) -> list[EpisodeHit]:
        text = (query or "").strip()
        if not text:
            return []
        self.backfill(limit=BACKFILL_LIMIT)
        self.encode_pending(limit=BACKFILL_LIMIT)
        try:
            matrix, _encoder_name = encode_matrix([text], self._encoder)
        except Exception:
            return []
        if matrix.shape[0] == 0:
            return []
        query_vec = matrix[0]
        hits: list[EpisodeHit] = []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT created_at, snippet, vector
                FROM episodes
                WHERE vector IS NOT NULL
                """
            ).fetchall()
        for row in rows:
            blob = row["vector"]
            if not blob:
                continue
            vec = _unpack(blob)
            if vec.shape != query_vec.shape:
                continue
            score = float(vec @ query_vec)
            if score < threshold:
                continue
            hits.append(
                EpisodeHit(
                    created_at=row["created_at"] or "",
                    snippet=row["snippet"] or "",
                    score=score,
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:limit]

    def backfill(self, limit: int = BACKFILL_LIMIT) -> int:
        """Index a bounded slice of older transcript pairs. Cursor advances."""
        if self._history is None or limit <= 0:
            return 0
        scan_id = int(self._meta_get("scan_id", "0") or "0")
        rows = self._history.turns_after(scan_id, limit=80)
        if not rows:
            return 0
        added = 0
        last_complete = scan_id
        index = 0
        while index < len(rows) and added < limit:
            row = rows[index]
            if row["role"] != "user":
                last_complete = int(row["id"])
                index += 1
                continue
            if index + 1 >= len(rows):
                break
            nxt = rows[index + 1]
            if nxt["role"] != "assistant":
                last_complete = int(row["id"])
                index += 1
                continue
            if is_substantive_utterance(row["content"]) and not self._has(
                int(row["id"])
            ):
                self._insert(
                    int(row["id"]),
                    row["created_at"],
                    _snippet(
                        row["created_at"],
                        row["content"],
                        nxt["content"],
                    ),
                    row["content"],
                )
                added += 1
            last_complete = int(nxt["id"])
            index += 2
        self._meta_set("scan_id", str(last_complete))
        return added

    def encode_pending(self, limit: int = BACKFILL_LIMIT) -> int:
        enc = resolve_encoder(self._encoder)
        name = getattr(enc, "name", "custom")
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT turn_id, snippet, embed_text FROM episodes
                WHERE vector IS NULL OR encoder != ?
                LIMIT ?
                """,
                (name, int(limit)),
            ).fetchall()
        encoded = 0
        for row in rows:
            source = (row["embed_text"] or row["snippet"] or "").strip()
            try:
                matrix, used = encode_matrix([source], self._encoder)
            except Exception:
                continue
            if matrix.shape[0] == 0:
                continue
            with self._lock:
                self._conn.execute(
                    """
                    UPDATE episodes SET vector = ?, encoder = ?
                    WHERE turn_id = ?
                    """,
                    (_pack(matrix[0]), used, row["turn_id"]),
                )
                self._conn.commit()
            encoded += 1
        return encoded

    def _has(self, turn_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM episodes WHERE turn_id = ?",
                (turn_id,),
            ).fetchone()
        return row is not None

    def _insert(
        self,
        turn_id: int,
        created_at: str,
        snippet: str,
        embed_text: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO episodes (
                    turn_id, created_at, snippet, embed_text, vector, encoder
                )
                VALUES (?, ?, ?, ?, NULL, '')
                ON CONFLICT(turn_id) DO NOTHING
                """,
                (turn_id, created_at or "", snippet, (embed_text or "").strip()),
            )
            self._conn.commit()

    def _meta_get(self, key: str, default: str) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM episode_meta WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return default
        return str(row["value"])

    def _meta_set(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO episode_meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
            self._conn.commit()
