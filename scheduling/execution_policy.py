"""Execution policy for system-triggered actions (reminders, etc.).

Presence detection is out of scope for v1. Defaults assume the PC must
be unlocked before user-facing delivery.
"""

from __future__ import annotations

import getpass
import os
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
    """Detect session lock via loginctl (+ GNOME screensaver when available).

    Picks the graphical user session (``Display`` / seat + x11|wayland),
    never the ``manager`` session — that one always reports unlocked and
    caused reminders to speak over a locked desktop.
    """

    def is_unlocked(self) -> bool:
        try:
            if self._gnome_screensaver_active():
                return False
            session = self._graphical_session_id()
            if session is None:
                # No graphical session to reason about — do not block.
                return True
            locked = self._locked_hint(session)
            if locked is None:
                return True
            return not locked
        except Exception:
            return True

    def _locked_hint(self, session: str) -> bool | None:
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
            return None
        value = (result.stdout or "").strip().lower()
        if value in ("yes", "true", "1"):
            return True
        if value in ("no", "false", "0"):
            return False
        return None

    def _graphical_session_id(self) -> str | None:
        user = os.environ.get("USER") or getpass.getuser()
        display = self._user_display_session(user)
        if display:
            return display

        result = subprocess.run(
            ["loginctl", "list-sessions", "--no-legend"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if result.returncode != 0:
            return None

        candidates: list[tuple[int, str]] = []
        for line in (result.stdout or "").splitlines():
            parts = line.split()
            if len(parts) < 1:
                continue
            session_id = parts[0]
            meta = self._session_meta(session_id)
            if meta.get("class") == "manager":
                continue
            score = 0
            if meta.get("class") == "user":
                score += 10
            if meta.get("type") in ("x11", "wayland", "mir"):
                score += 5
            if meta.get("seat"):
                score += 3
            if meta.get("active") == "yes":
                score += 1
            if score > 0:
                candidates.append((score, session_id))

        if not candidates:
            return None
        candidates.sort(key=lambda item: (-item[0], item[1]))
        return candidates[0][1]

    def _user_display_session(self, user: str) -> str | None:
        result = subprocess.run(
            [
                "loginctl",
                "show-user",
                user,
                "-p",
                "Display",
                "--value",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if result.returncode != 0:
            return None
        value = (result.stdout or "").strip()
        return value or None

    def _session_meta(self, session: str) -> dict[str, str]:
        result = subprocess.run(
            [
                "loginctl",
                "show-session",
                session,
                "-p",
                "Class",
                "-p",
                "Type",
                "-p",
                "Seat",
                "-p",
                "Active",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        meta: dict[str, str] = {}
        if result.returncode != 0:
            return meta
        for line in (result.stdout or "").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            meta[key.strip().lower()] = value.strip().lower()
        return meta

    def _gnome_screensaver_active(self) -> bool:
        """True when GNOME reports the screensaver/lock as active."""
        try:
            result = subprocess.run(
                [
                    "busctl",
                    "--user",
                    "call",
                    "org.gnome.ScreenSaver",
                    "/org/gnome/ScreenSaver",
                    "org.gnome.ScreenSaver",
                    "GetActive",
                ],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if result.returncode != 0:
                return False
            # busctl prints: b true / b false
            out = (result.stdout or "").strip().lower()
            return out.endswith("true") or " b true" in f" {out}"
        except Exception:
            return False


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
    unlocked = lock_probe.is_unlocked()
    if not unlocked:
        print("[reminder] policy: PC locked — hold delivery")
    return unlocked
