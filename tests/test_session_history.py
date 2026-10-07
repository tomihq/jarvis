"""SessionHistoryStore FTS + SessionMemory hook."""

from state.jarvis_state import JarvisState
from state.session_history import SessionHistoryStore
from state.session_memory import SessionMemory
from tools import session_search_tools


def test_fts_search_and_browse(tmp_path):
    store = SessionHistoryStore(tmp_path / "history.db")
    store.append("user", "I like TypeScript for frontend work")
    store.append("assistant", "Noted about TypeScript")
    store.append("user", "unrelated weather chat")

    hits = store.search("TypeScript")
    assert len(hits) >= 1
    assert any("TypeScript" in h["content"] for h in hits)

    recent = store.browse(limit=2)
    assert len(recent) == 2
    store.close()


def test_session_memory_hook_and_tool(tmp_path):
    db = tmp_path / "sessions" / "history.db"
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        sessions_db_path=db,
    )
    state.session.remember_user("talk about go interfaces later")
    state.session.remember_assistant("sure, go interfaces")

    found = session_search_tools.session_search("interfaces")
    assert found["ok"] is True
    assert found["count"] >= 1


def test_hook_survives_trim(tmp_path):
    mem = SessionMemory()
    store = SessionHistoryStore(tmp_path / "h.db")
    mem.attach_history_hook(store.append)
    mem.remember_user("unique-needle-xyz prefer concise")
    for i in range(20):
        mem.remember_user(f"pad {i}")
    assert len(mem.history()) == 6
    hits = store.search("unique-needle-xyz")
    assert len(hits) == 1
