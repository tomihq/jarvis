"""Setup capability matrix: chat/core/voice phase + requirements contracts."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis_cli.setup.deps import (
    _PipPlan,
    _PipTracker,
    parse_pip_line,
    requirements_core,
    requirements_voice,
)
from jarvis_cli.setup.plan import (
    SETUP_PHASES,
    VOICE_ONLY_REQUIREMENT_NAMES,
    phases_for_choice,
)

ROOT = Path(__file__).resolve().parents[2]


def test_phases_for_choice_matrix():
    assert phases_for_choice("chat") == ("core", "model", "chat")
    assert phases_for_choice("voice") == ("core", "model", "voice")
    assert phases_for_choice("voice+chat") == ("core", "model", "chat", "voice")


def test_chat_phases_never_include_voice():
    assert "voice" not in phases_for_choice("chat")


def test_unknown_choice_raises():
    with pytest.raises(ValueError, match="unknown setup choice"):
        phases_for_choice("telepathy")


def test_setup_phases_table_complete():
    assert set(SETUP_PHASES) == {"chat", "voice", "voice+chat"}


def _req_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").lower()


def test_core_requirements_exclude_voice_packages():
    core = _req_text(requirements_core(ROOT))
    for name in VOICE_ONLY_REQUIREMENT_NAMES:
        assert name.lower() not in core, f"{name} must not be in core.txt"


def test_voice_requirements_include_audio_stack():
    voice = _req_text(requirements_voice(ROOT))
    for name in ("sounddevice", "faster-whisper", "openwakeword", "speechbrain"):
        assert name in voice


def test_core_documents_cpu_torch():
    core = requirements_core(ROOT).read_text(encoding="utf-8")
    assert "CPU" in core or "cpu" in core.lower()
    assert "sentence-transformers" in core.lower()


def test_base_txt_aliases_core():
    base = (ROOT / "requirements" / "base.txt").read_text(encoding="utf-8")
    assert "core.txt" in base


def test_parse_pip_line_sets_single_current_package():
    tracker = _PipTracker(
        phase="core_deps",
        progress_from=0.0,
        progress_to=1.0,
        plan=_PipPlan(names=["torch"], sizes={"torch": 100}),
    )
    parse_pip_line("Downloading torch-2.0.0-cp313-manylinux.whl (10 MB)", tracker)
    assert tracker.current.startswith("Downloading torch")
    parse_pip_line("Downloading numpy-2.0.0-cp313-manylinux.whl (5 MB)", tracker)
    assert "numpy" in tracker.current
    # Still a single current string (replaced, not stacked).
    assert "\n" not in tracker.current


def test_parse_pip_line_percent_updates_frac():
    tracker = _PipTracker(
        phase="core_deps",
        progress_from=0.0,
        progress_to=1.0,
        plan=_PipPlan(names=["torch"], sizes={"torch": 1000}),
    )
    tracker.set_current("Downloading torch", size=1000)
    parse_pip_line("━━━━━━━━━━━━━━━━━━━━ 45% 0:01:00", tracker)
    assert tracker.current_frac == pytest.approx(0.45)


def test_choice_to_worker_actions_are_disjoint_for_chat(monkeypatch):
    """Chat must never invoke the voice install entrypoint."""
    called: list[str] = []

    import jarvis_cli.setup.deps as deps
    import jarvis_cli.setup.chat as chat_mod
    import jarvis_cli.setup.voice as voice_mod

    monkeypatch.setattr(deps, "install_core_deps", lambda *a, **k: called.append("core"))
    monkeypatch.setattr(deps, "install_voice_deps", lambda *a, **k: called.append("voice"))
    monkeypatch.setattr(
        chat_mod.ChatSetup,
        "run",
        lambda self: called.append("chat") or 0,
    )
    monkeypatch.setattr(
        voice_mod.VoiceSetup,
        "run",
        lambda self, **k: called.append("voice_setup") or 0,
    )

    # Simulate wizard routing from the phase matrix (same contract as Go).
    for phase in phases_for_choice("chat"):
        if phase == "core":
            deps.install_core_deps()
        elif phase == "chat":
            chat_mod.ChatSetup().run()
        elif phase == "voice":
            voice_mod.VoiceSetup().run()

    assert called == ["core", "chat"]
    assert "voice" not in called
    assert "voice_setup" not in called


def test_voice_plus_chat_order():
    assert list(phases_for_choice("voice+chat")) == ["core", "model", "chat", "voice"]
