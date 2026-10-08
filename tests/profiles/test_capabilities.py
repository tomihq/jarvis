"""Capability installed/enabled lifecycle (setup / config)."""

from __future__ import annotations

import json

import pytest

from jarvis_cli.setup.capabilities import (
    CapabilityState,
    chat_enabled,
    ensure_capabilities,
    load_capabilities,
    migrate_capabilities_if_needed,
    save_capabilities,
    update_capability,
    voice_enabled,
    voice_installed,
)
from jarvis_cli.setup.chat import ChatSetup
from jarvis_cli.setup.deps import SetupError


@pytest.fixture()
def profile_env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    cfg_root = tmp_path / "config"
    monkeypatch.setenv("JARVIS_DATA_ROOT", str(data))
    monkeypatch.setenv("JARVIS_CONFIG_ROOT", str(cfg_root))
    monkeypatch.setenv("JARVIS_PROFILE", "testcap")
    from config import apply_profile

    apply_profile("testcap")
    return tmp_path


def test_chat_setup_is_honest_noop(profile_env, capsys):
    code = ChatSetup().run()
    assert code == 0
    out = capsys.readouterr().out
    assert "Chat enabled" in out
    assert "No additional configuration" in out
    assert chat_enabled() is True
    assert load_capabilities()["chat"].installed is True
    # Voice untouched
    assert voice_enabled() is False
    assert voice_installed() is False


def test_voice_failure_does_not_clear_chat(profile_env, monkeypatch):
    ChatSetup().run()
    assert chat_enabled() is True

    def boom():
        raise SetupError("simulated install failure", phase="voice-deps")

    monkeypatch.setattr(
        "jarvis_cli.setup.voice.install_voice_deps",
        boom,
    )
    from jarvis_cli.setup.voice import VoiceSetup

    code = VoiceSetup().run(install=True, enroll=False)
    assert code == 1
    assert chat_enabled() is True
    assert voice_enabled() is False
    assert voice_installed() is False


def test_phased_voice_commit(profile_env, monkeypatch):
    ChatSetup().run()

    monkeypatch.setattr(
        "jarvis_cli.setup.voice.install_voice_deps",
        lambda: None,
    )
    monkeypatch.setattr(
        "jarvis_cli.setup.voice.voice_deps_installed",
        lambda: False,
    )
    monkeypatch.setattr(
        "jarvis_cli.setup.voice.voice_installed",
        lambda: False,
    )

    def fail_enroll(self):
        raise SetupError("enroll blew up", phase="enroll")

    monkeypatch.setattr(
        "jarvis_cli.setup.voice.VoiceSetup._enroll",
        fail_enroll,
    )
    from jarvis_cli.setup.voice import VoiceSetup

    code = VoiceSetup().run(install=True, enroll=True)
    assert code == 1
    assert chat_enabled() is True
    caps = load_capabilities()
    assert caps["voice"].installed is True
    assert caps["voice"].enabled is False


def test_legacy_migration_with_voice_artifacts(profile_env):
    from config import CONFIG_PATH, VOICE_DIR, VOICE_EMBEDDINGS, VOICE_PROFILE, ensure_dirs

    ensure_dirs()
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    VOICE_PROFILE.write_text("{}", encoding="utf-8")
    VOICE_EMBEDDINGS.write_bytes(b"not-a-real-npy")
    # On-disk config without capabilities
    CONFIG_PATH.write_text(
        json.dumps({"user_name": "Ada", "home_city": "BA"}),
        encoding="utf-8",
    )

    caps = migrate_capabilities_if_needed()
    assert caps["chat"].enabled is True
    assert caps["voice"].enabled is True
    assert caps["voice"].installed is True
    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    assert "capabilities" in raw


def test_fresh_profile_stays_disabled_until_setup(profile_env):
    from config import CONFIG_PATH, ensure_dirs

    ensure_dirs()
    assert not CONFIG_PATH.exists()
    caps = migrate_capabilities_if_needed()
    assert caps["chat"].enabled is False
    assert caps["voice"].enabled is False
    assert CONFIG_PATH.exists()


def test_update_capability_is_merge_safe(profile_env):
    save_capabilities(
        {
            "chat": CapabilityState(installed=True, enabled=True),
            "voice": CapabilityState(installed=False, enabled=False),
        }
    )
    update_capability("voice", installed=True, enabled=False)
    caps = load_capabilities()
    assert caps["chat"].enabled is True
    assert caps["voice"].installed is True
    assert caps["voice"].enabled is False


def test_ensure_capabilities_idempotent(profile_env):
    ChatSetup().run()
    a = ensure_capabilities()
    b = ensure_capabilities()
    assert a == b
