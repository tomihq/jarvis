"""Phase 0: isolated profiles, onboard, models schema, generic personality."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


@pytest.fixture()
def profile_roots(tmp_path):
    data = tmp_path / "data"
    cfg = tmp_path / "config"
    data.mkdir()
    cfg.mkdir()
    keys = ("JARVIS_DATA_ROOT", "JARVIS_CONFIG_ROOT", "JARVIS_PROFILE")
    old = {k: os.environ.get(k) for k in keys}
    os.environ["JARVIS_DATA_ROOT"] = str(data)
    os.environ["JARVIS_CONFIG_ROOT"] = str(cfg)
    os.environ.pop("JARVIS_PROFILE", None)
    import config

    config.apply_profile("default")
    try:
        yield data, cfg
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        config.apply_profile(os.environ.get("JARVIS_PROFILE"))


def test_two_profiles_different_data_dirs(profile_roots):
    import config

    config.apply_profile("alice")
    alice_dir = Path(config.DATA_DIR)
    config.apply_profile("bob")
    bob_dir = Path(config.DATA_DIR)

    assert alice_dir != bob_dir
    assert alice_dir.name == "alice"
    assert bob_dir.name == "bob"
    assert "profiles" in alice_dir.parts
    assert "profiles" in bob_dir.parts


def test_onboard_writes_user_name(profile_roots):
    from jarvis_cli.__main__ import main

    rc = main(
        [
            "onboard",
            "--non-interactive",
            "--profile",
            "alice",
            "--name",
            "Alice",
            "--city",
            "Buenos Aires",
            "--timezone",
            "America/Argentina/Buenos_Aires",
        ]
    )
    assert rc == 0

    import config

    config.apply_profile("alice")
    cfg = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert cfg["user_name"] == "Alice"
    assert cfg["home_city"] == "Buenos Aires"
    assert cfg["calendar_timezone"] == "America/Argentina/Buenos_Aires"


def test_models_schema_present(profile_roots):
    import config

    config.apply_profile("models-test")
    config.ensure_dirs()
    models = config.default_models_config()
    assert "coordinator" in models
    assert models["coordinator"]["provider"] == "ollama"
    assert "specialists" in models
    for role in ("code", "research", "write"):
        assert role in models["specialists"]
        assert models["specialists"][role]["provider"] == "ollama"

    from jarvis_cli.__main__ import main

    assert (
        main(
            [
                "onboard",
                "--non-interactive",
                "--profile",
                "models-test",
                "--name",
                "Sam",
                "--city",
                "Madrid",
                "--timezone",
                "Europe/Madrid",
            ]
        )
        == 0
    )
    config.apply_profile("models-test")
    cfg = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert "models" in cfg
    assert cfg["models"]["coordinator"]["provider"] == "ollama"


def test_personality_seed_without_tom(profile_roots):
    import config

    config.apply_profile("seed-test")
    config.ensure_dirs()
    text = config.PERSONALITY_PATH.read_text(encoding="utf-8")
    assert "Tom" not in text
    assert "Jarvis" in text

    bundled = (
        Path(__file__).resolve().parent.parent
        / "prompts"
        / "personality.txt"
    ).read_text(encoding="utf-8")
    assert "Tom" not in bundled


def test_default_user_name_is_placeholder(profile_roots):
    import config

    assert config.DEFAULT_USER_NAME != "Tom"
    assert config.DEFAULT_USER_NAME  # non-empty placeholder
