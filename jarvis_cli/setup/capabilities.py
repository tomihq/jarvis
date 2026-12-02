"""Capability installed/enabled state — source of truth in profile config.json."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CAPABILITY_IDS = ("chat", "voice")


@dataclass(frozen=True)
class CapabilityState:
    installed: bool = False
    enabled: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {"installed": self.installed, "enabled": self.enabled}


def default_capabilities() -> dict[str, CapabilityState]:
    return {
        "chat": CapabilityState(),
        "voice": CapabilityState(),
    }


def _parse_cap(raw: Any) -> CapabilityState:
    if not isinstance(raw, dict):
        return CapabilityState()
    return CapabilityState(
        installed=bool(raw.get("installed")),
        enabled=bool(raw.get("enabled")),
    )


def _caps_from_cfg(cfg: dict[str, Any]) -> dict[str, CapabilityState]:
    block = cfg.get("capabilities")
    if not isinstance(block, dict):
        return default_capabilities()
    return {cid: _parse_cap(block.get(cid)) for cid in CAPABILITY_IDS}


def _caps_to_cfg_block(caps: dict[str, CapabilityState]) -> dict[str, Any]:
    return {cid: caps[cid].to_dict() for cid in CAPABILITY_IDS}


def _read_config() -> dict[str, Any]:
    from config import CONFIG_PATH, default_config, ensure_dirs

    ensure_dirs()
    cfg = default_config()
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def _write_config(cfg: dict[str, Any]) -> None:
    from config import CONFIG_PATH, ensure_dirs

    ensure_dirs()
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=CONFIG_PATH.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps(cfg, indent=2) + "\n")
            stream.close()
            temporary.replace(CONFIG_PATH)
        finally:
            temporary.unlink(missing_ok=True)


def _voice_artifacts_present() -> bool:
    from config import VOICE_EMBEDDINGS, VOICE_PROFILE

    return VOICE_PROFILE.exists() and VOICE_EMBEDDINGS.exists()


def _on_disk_has_capabilities() -> bool:
    from config import CONFIG_PATH

    if not CONFIG_PATH.exists():
        return False
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    return isinstance(raw.get("capabilities"), dict)


def _on_disk_raw() -> dict[str, Any] | None:
    from config import CONFIG_PATH

    if not CONFIG_PATH.exists():
        return None
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return raw if isinstance(raw, dict) else None


def _looks_like_legacy_profile() -> bool:
    """True when on-disk config predates the capabilities block."""
    raw = _on_disk_raw()
    if raw is None:
        return False
    if "capabilities" in raw:
        return False
    # Any persisted profile fields imply a pre-capabilities install.
    for key in ("user_name", "home_city", "whisper_model", "tts_voice", "models"):
        if key in raw:
            return True
    return _voice_artifacts_present()


def migrate_capabilities_if_needed(cfg: dict[str, Any] | None = None) -> dict[str, CapabilityState]:
    """Persist capabilities once when the on-disk file lacks the block."""
    if cfg is None:
        cfg = _read_config()

    if _on_disk_has_capabilities():
        return _caps_from_cfg(cfg)

    caps = default_capabilities()
    if _voice_artifacts_present():
        caps["chat"] = CapabilityState(installed=True, enabled=True)
        caps["voice"] = CapabilityState(installed=True, enabled=True)
    elif _looks_like_legacy_profile():
        # Pre-capabilities install without voice enrollment still had chat/UI.
        caps["chat"] = CapabilityState(installed=True, enabled=True)
    # else: fresh profile — leave both disabled until ChatSetup / VoiceSetup

    cfg["capabilities"] = _caps_to_cfg_block(caps)
    _write_config(cfg)
    return caps


def ensure_capabilities() -> dict[str, CapabilityState]:
    if _on_disk_has_capabilities():
        return _caps_from_cfg(_read_config())
    return migrate_capabilities_if_needed()


def load_capabilities() -> dict[str, CapabilityState]:
    return ensure_capabilities()


def save_capabilities(caps: dict[str, CapabilityState]) -> None:
    cfg = _read_config()
    cfg["capabilities"] = _caps_to_cfg_block(caps)
    _write_config(cfg)


def update_capability(
    capability_id: str,
    *,
    installed: bool | None = None,
    enabled: bool | None = None,
) -> CapabilityState:
    if capability_id not in CAPABILITY_IDS:
        raise ValueError(f"unknown capability: {capability_id!r}")
    caps = load_capabilities()
    current = caps[capability_id]
    caps[capability_id] = CapabilityState(
        installed=current.installed if installed is None else installed,
        enabled=current.enabled if enabled is None else enabled,
    )
    save_capabilities(caps)
    return caps[capability_id]


def chat_installed() -> bool:
    return load_capabilities()["chat"].installed


def chat_enabled() -> bool:
    return load_capabilities()["chat"].enabled


def voice_installed() -> bool:
    return load_capabilities()["voice"].installed


def voice_enabled() -> bool:
    return load_capabilities()["voice"].enabled


def has_valid_initial_config(*, setup_marker: Path | None = None) -> bool:
    """True when base env exists and at least one communication capability is enabled."""
    from jarvis_cli.setup.deps import repo_root, setup_marker_path, venv_python

    marker = setup_marker if setup_marker is not None else setup_marker_path(repo_root())
    if not marker.is_file():
        return False
    if not venv_python(repo_root()).is_file():
        return False
    caps = load_capabilities()
    return any(caps[cid].enabled for cid in CAPABILITY_IDS)


def capabilities_as_dict() -> dict[str, Any]:
    caps = load_capabilities()
    return {cid: caps[cid].to_dict() for cid in CAPABILITY_IDS}
