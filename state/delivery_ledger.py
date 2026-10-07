"""Durable record of DelayedJob ids whose TTS/delivery already ran.

Emit may be at-least-once after a crash; speaking the same job twice is not.
This ledger bounds duplicate speak without requiring exactly-once emit.
"""

from __future__ import annotations

import json
from pathlib import Path


class DeliveryLedger:
    """Append-only-ish set of spoken job ids under the profile tasks dir."""

    def __init__(self, path: Path):
        self.path = path
        self._spoken: set[str] = set()
        self._load()

    def was_spoken(self, job_id: str) -> bool:
        return bool(job_id) and job_id in self._spoken

    def mark_spoken(self, job_id: str) -> None:
        if not job_id or job_id in self._spoken:
            return
        self._spoken.add(job_id)
        self._save()

    def spoken_ids(self) -> frozenset[str]:
        return frozenset(self._spoken)

    def _load(self) -> None:
        if not self.path.exists():
            self._spoken = set()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._spoken = set()
            return
        ids = raw.get("spoken_job_ids", raw if isinstance(raw, list) else [])
        self._spoken = {str(x) for x in ids if x}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "spoken_job_ids": sorted(self._spoken),
        }
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
