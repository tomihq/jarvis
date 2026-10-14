"""Smoke tests for memory/task tools bound to JarvisState (no Ollama)."""

from state.jarvis_state import JarvisState
from tools import memory_tools, task_tools


def test_tools_bound_via_jarvis_state(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )

    memory_tools.set_turn_user_text(
        "Remember that I want you to challenge my tech decisions"
    )
    try:
        remembered = memory_tools.memory_remember(
            "Challenge my tech decisions",
            kind="preference",
            always_inject=True,
        )
        assert remembered["ok"] is True
    finally:
        memory_tools.clear_turn_user_text()

    listed = memory_tools.memory_list(kind="preference")
    assert listed["count"] == 1

    created = task_tools.tasks_create_many(
        "SO #1\nSO #2\nÁlgebra #1\nÁlgebra #2",
        tags="estudios",
    )
    assert created["ok"] is True
    assert created["proposed"] is True
    created = task_tools.tasks_confirm_pending()
    assert created["count"] == 4

    pending = task_tools.tasks_list(status="open")
    assert pending["count"] == 4

    done = task_tools.tasks_complete(title_contains="Álgebra #1")
    assert done["proposed"] is True
    done = task_tools.tasks_confirm_pending()
    assert done["ok"] is True
    assert done["task"]["status"] == "done"

    # Second consumer on same files sees the same data.
    other = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    assert len(other.tasks.list(status="open")) == 3
    assert len(other.long_term.list(kind="preference")) == 1

    # Session reset does not wipe persistent stores.
    state.session.remember_user("hi")
    state.reset_session()
    assert state.session.history() == []
    assert len(state.tasks.list(status="open")) == 3
