"""Resolve Jarvis profile id and filesystem roots.

Layout (per profile)::

    ~/.local/share/jarvis-assistant/profiles/<id>/
      config.json
      secrets.env
      personality.md
      voice/  memory/  sessions/  tasks/

Shared (not per-profile)::

    ~/.local/share/jarvis-assistant/piper/
    ~/.local/share/jarvis-assistant/speechbrain-spkrec/

OAuth / device credentials (per profile)::

    ~/.config/jarvis-assistant/profiles/<id>/

Override roots for tests via ``JARVIS_DATA_ROOT`` / ``JARVIS_CONFIG_ROOT``.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_PROFILE_ID = "default"
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def resolve_profile_id(explicit: str | None = None) -> str:
    """Return active profile id from arg, else ``JARVIS_PROFILE``, else default."""
    raw = (explicit if explicit is not None else os.environ.get("JARVIS_PROFILE")) or ""
    raw = raw.strip()
    if not raw:
        return DEFAULT_PROFILE_ID
    if not _PROFILE_ID_RE.fullmatch(raw):
        raise ValueError(
            f"Invalid JARVIS_PROFILE {raw!r}: use letters, digits, "
            "._- (max 64 chars)"
        )
    return raw


def data_root() -> Path:
    """Shared assistant data root (piper, speechbrain, profiles/)."""
    override = os.environ.get("JARVIS_DATA_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".local" / "share" / "jarvis-assistant").resolve()


def config_root() -> Path:
    """Shared config root (oauth creds under profiles/<id>/)."""
    override = os.environ.get("JARVIS_CONFIG_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".config" / "jarvis-assistant").resolve()


def profile_data_home(profile_id: str | None = None) -> Path:
    return data_root() / "profiles" / resolve_profile_id(profile_id)


def profile_config_home(profile_id: str | None = None) -> Path:
    return config_root() / "profiles" / resolve_profile_id(profile_id)


def shared_piper_dir() -> Path:
    return data_root() / "piper"


def shared_speechbrain_dir() -> Path:
    return data_root() / "speechbrain-spkrec"


def legacy_flat_voice_dir() -> Path:
    return data_root() / "voice"


def legacy_flat_memory_dir() -> Path:
    return data_root() / "memory"


def legacy_flat_tasks_dir() -> Path:
    return data_root() / "tasks"


def legacy_config_path() -> Path:
    return config_root() / "config.json"
