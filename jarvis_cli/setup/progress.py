"""Persist the first-run plan in the active profile."""

from jarvis_cli.setup.capabilities import _read_config, _write_config, load_capabilities
from jarvis_cli.setup.deps import setup_marker_path, venv_python
from jarvis_cli.setup.plan import SETUP_PHASES


def setup_progress(mode: str | None = None) -> dict:
    caps = load_capabilities()
    cfg = _read_config()
    pending = cfg.get("initial_setup") or {}
    if mode == "complete":
        cfg.pop("initial_setup", None)
        _write_config(cfg)
        pending = {}
    elif mode is not None:
        pending["mode"] = mode
        cfg["initial_setup"] = pending
        _write_config(cfg)

    active_mode = pending.get("mode")
    core_ready = setup_marker_path().is_file() and venv_python().is_file()
    return {
        "mode": active_mode if active_mode in SETUP_PHASES else "",
        "core_ready": core_ready,
        "model_verified": pending.get("model_verified") is True,
        "chat_enabled": caps["chat"].enabled,
        "voice_enabled": caps["voice"].enabled,
    }
