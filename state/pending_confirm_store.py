"""Durable snapshot of the active USER_CONFIRMATION payload.

JSON stores are not transactional across files — this is best-effort so a
goodbye/idle reset can cancel a mid-propose without leaving a ghost task,
and so a crash mid-propose does not leave an orphan file forever.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class PendingConfirmStore:
    def __init__(self, path: Path):
        self.path = path

    def save(self, payload: dict[str, Any] | None) -> None:
        if payload is None:
            self.clear()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {"pending": dict(payload)},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        pending = raw.get("pending") if isinstance(raw, dict) else None
        return dict(pending) if isinstance(pending, dict) else None

    def clear(self) -> None:
        if self.path.exists():
            try:
                self.path.unlink()
            except OSError:
                pass

    def exists(self) -> bool:
        return self.path.exists()
