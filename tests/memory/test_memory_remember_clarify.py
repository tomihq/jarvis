"""Host defense: empty/placeholder remember fails; ask when content missing."""

from state.jarvis_state import JarvisState
from tools import memory_tools


def _bind(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )


def test_memory_remember_rejects_empty_content(tmp_path):
    _bind(tmp_path)

    for bad in ("", "   ", "\n\t"):
        result = memory_tools.memory_remember(bad, kind="fact")
        assert result["ok"] is False
        assert "placeholder" in result["error"] or "ask the user" in result["error"]

    assert memory_tools.memory_list()["count"] == 0


def test_memory_remember_rejects_placeholder_content(tmp_path):
    """Live failure: model stored 'something to remember' for a vague ask."""
    _bind(tmp_path)

    placeholders = (
        "something to remember",
        "something",
        "something for me",
        "this",
        "that",
        "a note",
        "remember this",
        "algo para recordar",
        "algo",
        "User asked me to remember something",
        # Live failure: model stringified a missing arg.
        "None",
        "null",
        "undefined",
        # Live failure: model stored the meta-ask itself as content.
        "Jarvis, I need you to remember something",
        "I need you to remember something",
        "remember something for me",
    )
    for bad in placeholders:
        result = memory_tools.memory_remember(bad, kind="fact")
        assert result["ok"] is False, bad
        assert "ask the user" in result["error"]

    assert memory_tools.memory_list()["count"] == 0


def test_memory_remember_accepts_concrete_content(tmp_path):
    _bind(tmp_path)

    memory_tools.set_turn_user_text("I prefer short answers")
    try:
        result = memory_tools.memory_remember(
            "Prefer short answers",
            kind="preference",
            scope="user",
        )
        assert result["ok"] is True
        assert result["entry"]["content"] == "Prefer short answers"
    finally:
        memory_tools.clear_turn_user_text()


def test_memory_prompt_requires_ask_when_content_missing():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2]
        / "prompts"
        / "tools"
        / "memory.md"
    ).read_text(encoding="utf-8")
    lowered = text.lower()
    assert "memory write precondition" in lowered
    assert "i need you to remember something" in lowered
    assert "what do you want me to remember" in lowered
    assert "content=unknown" in lowered.replace(" ", "")
    assert "intention to remember is not content" in lowered
    assert "not_authorized" in lowered
    assert "host enforces a write policy" in lowered


def test_system_prompt_companion_clarify():
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[2] / "prompts" / "system.txt"
    ).read_text(encoding="utf-8")
    assert "CLARIFY LIKE A COMPANION" in text
    assert "ask that one question" in text.lower()
