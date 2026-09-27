"""Internal events emitted by DelayedJobService.

ReminderTriggered means the job reached fire_at and the event was
generated — not that the user heard TTS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ReminderTriggered:
    job_id: str
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    require_unlocked: bool = True
    require_user_present: bool = False
    task_id: str | None = None
