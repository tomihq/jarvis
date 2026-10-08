"""NDJSON event protocol for Go-owned setup UI.

When events mode is enabled (``--events`` / ``JARVIS_SETUP_EVENTS=1``),
setup workers emit one JSON object per line on stdout. Human-readable
prints are suppressed so ``bin/jarvis`` remains the terminal owner.

Protocol (selected fields):

======= ============================================================
event   fields
======= ============================================================
phase_started   id, label
progress        id, value (0..1), message?, eta_seconds?
log             level (info|warn|error|debug), message
phase_completed id
phase_failed    id, message
status          message          (transient UI status line)
done            ok, message?
======= ============================================================
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_EVENTS = False


def enable_events(enabled: bool = True) -> None:
    global _EVENTS
    _EVENTS = bool(enabled)


def events_enabled() -> bool:
    if _EVENTS:
        return True
    return os.environ.get("JARVIS_SETUP_EVENTS", "").strip() in ("1", "true", "yes")


def emit(event: str, **fields: Any) -> None:
    """Emit one protocol event (no-op when events mode is off)."""
    if not events_enabled():
        return
    payload: dict[str, Any] = {"event": event}
    payload.update(fields)
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def human(msg: str = "", *, file=None) -> None:
    """Print for humans only when not in events mode."""
    if events_enabled():
        return
    print(msg, file=file or sys.stdout, flush=True)


def phase_started(phase_id: str, label: str) -> None:
    emit("phase_started", id=phase_id, label=label)


def progress(
    phase_id: str,
    value: float,
    message: str | None = None,
    *,
    eta_seconds: float | None = None,
) -> None:
    fields: dict[str, Any] = {"id": phase_id, "value": max(0.0, min(1.0, float(value)))}
    if message:
        fields["message"] = message
    if eta_seconds is not None and eta_seconds >= 0:
        fields["eta_seconds"] = float(eta_seconds)
    emit("progress", **fields)


def log(message: str, *, level: str = "info") -> None:
    emit("log", level=level, message=message)


def status(message: str) -> None:
    emit("status", message=message)


def phase_completed(phase_id: str) -> None:
    emit("phase_completed", id=phase_id)


def phase_failed(phase_id: str, message: str) -> None:
    emit("phase_failed", id=phase_id, message=message)


def done(ok: bool, message: str | None = None) -> None:
    fields: dict[str, Any] = {"ok": bool(ok)}
    if message:
        fields["message"] = message
    emit("done", **fields)
