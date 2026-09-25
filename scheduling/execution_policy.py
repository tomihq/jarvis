"""Execution policy for system-triggered actions (reminders, etc.).

Presence detection is out of scope for v1. Defaults assume the PC must
be unlocked before user-facing delivery.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutionPolicy:
    require_unlocked: bool = True
    require_user_present: bool = False


def default_policy() -> ExecutionPolicy:
    return ExecutionPolicy(
        require_unlocked=True,
        require_user_present=False,
    )


class SessionLockProbe:
    """Best-effort session lock check via loginctl LockedHint.

    If the probe cannot determine lock state, treats the session as
    unlocked so reminders are not silently dropped on unsupported hosts.
    """

    def is_unlocked(self) -> bool:
        try:
            session = self._active_session_id()
            if session is None:
                return True
            result = subprocess.run(
                [
                    "loginctl",
                    "show-session",
                    session,
                    "-p",
                    "LockedHint",
                    "--value",
                ],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if result.returncode != 0:
                return True
            value = (result.stdout or "").strip().lower()
            if value in ("yes", "true", "1"):
                return False
            return True
        except Exception:
            return True

    def _active_session_id(self) -> str | None:
        try:
            result = subprocess.run(
                ["loginctl", "list-sessions", "--no-legend"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if result.returncode != 0:
                return None
            for line in (result.stdout or "").splitlines():
                parts = line.split()
                if not parts:
                    continue
                # Columns: SESSION UID USER SEAT TTY
                session_id = parts[0]
                # Prefer sessions that look active (have a seat or tty).
                if len(parts) >= 4:
                    return session_id
            return None
        except Exception:
            return None


def may_deliver(
    *,
    require_unlocked: bool,
    require_user_present: bool,
    probe: SessionLockProbe | None = None,
) -> bool:
    """Return True if runtime may deliver a user-facing reminder now."""
    # Presence is not implemented in v1.
    _ = require_user_present
    if not require_unlocked:
        return True
    lock_probe = probe or SessionLockProbe()
    return lock_probe.is_unlocked()
