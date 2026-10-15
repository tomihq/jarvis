"""SessionMemory actor tagging."""

from state.session_memory import SessionMemory


def test_events_include_actor():
    mem = SessionMemory()
    mem.remember_action("mute", success=True, actor="intent_router")
    mem.remember_tool("weather", detail="BA", actor="general")

    events = mem.recent_events()
    assert events[0]["actor"] == "intent_router"
    assert events[1]["actor"] == "general"
    ctx = mem.events_context()
    assert "actor=intent_router" in ctx
    assert "actor=general" in ctx


def test_store_list_scope_clears_on_reset():
    mem = SessionMemory()
    mem.remember_store_list("list_tasks", None)
    assert mem.last_store_list == ("list_tasks", None)
    mem.reset()
    assert mem.last_store_list is None
