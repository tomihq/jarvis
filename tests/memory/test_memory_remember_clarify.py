"""Host defense: empty remember fails; ambiguous asks must not fake-succeed."""

from state.jarvis_state import JarvisState
from tools import memory_tools


def test_memory_remember_rejects_empty_content(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )

    for bad in ("", "   ", "\n\t"):
        result = memory_tools.memory_remember(bad, kind="fact")
        assert result["ok"] is False
        assert "content is required" in result["error"]

    assert memory_tools.memory_list()["count"] == 0


def test_memory_remember_accepts_concrete_content(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )

    result = memory_tools.memory_remember(
        "Prefer short answers",
        kind="preference",
        scope="user",
    )
    assert result["ok"] is True
    assert result["entry"]["content"] == "Prefer short answers"


def test_memory_prompt_requires_ask_when_content_missing():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2]
        / "prompts"
        / "tools"
        / "memory.txt"
    ).read_text(encoding="utf-8")
    assert "ask what to store first" in text.lower()
    assert "do not call memory_remember yet" in text.lower()


def test_system_prompt_companion_clarify():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2] / "prompts" / "system.txt"
    ).read_text(encoding="utf-8")
    assert "CLARIFY LIKE A COMPANION" in text
    assert "ask that one question" in text.lower()
