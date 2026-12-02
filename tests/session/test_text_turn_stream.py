"""Keyboard channel: shared text turn + streaming feed (no TTS)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from agents.agent import Agent
from agents.intent_router import IntentRouter
from agents.llm_client import FakeLLMClient, ModelCredentialsError
from features.session.text_turn import handle_user_text, is_goodbye, is_greeting
from features.ui.events import EventBus
from state.jarvis_state import JarvisState


def _msg(content: str, tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def _state(tmp_path):
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )


def test_goodbye_and_greeting_helpers():
    assert is_goodbye("bye jarvis")
    assert is_greeting("hey jarvis")
    assert is_greeting("hello")
    # Conversational follow-ups must hit the agent, not the greeting shortcut.
    assert not is_greeting("how are you bro?")
    assert not is_greeting("I'm fine, what about you bro?")


def test_bus_transcript_stream_lifecycle():
    bus = EventBus()
    events: list[dict] = []
    bus.subscribe(events.append)

    sid = bus.begin_transcript_stream("assistant")
    bus.append_transcript_stream(sid, "Hel")
    bus.append_transcript_stream(sid, "lo")
    bus.finalize_transcript_stream(sid, "Hello")

    types = [e["type"] for e in events]
    assert "transcript_start" in types
    assert "transcript_delta" in types
    assert "transcript_end" in types
    history = next(e for e in bus.snapshot() if e["type"] == "history")
    assert history["messages"][-1]["text"] == "Hello"


def test_bus_abandon_stream_removes_draft():
    bus = EventBus()
    sid = bus.begin_transcript_stream("assistant")
    bus.append_transcript_stream(sid, "draft")
    bus.abandon_transcript_stream(sid)
    history = next(e for e in bus.snapshot() if e["type"] == "history")
    assert history["messages"] == []


def test_agent_ask_streams_deltas(tmp_path):
    cfg = {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "models": {"coordinator": {"provider": "fake", "model": "t"}},
    }
    # Small talk skips the extractor (StoreGate), so the first and only call
    # is the streamed coordinator round.
    fake = FakeLLMClient(
        responses=[_msg("Hi there")],
        stream_pieces=["Hi ", "there"],
    )
    agent = Agent(cfg, _state(tmp_path), llm=fake, model="t")
    deltas: list[str] = []
    answer = agent.ask("hello", on_delta=deltas.append)
    assert answer == "Hi there"
    assert deltas == ["Hi ", "there"]
    assert len(fake.calls) == 1
    assert fake.calls[-1]["stream"] is True


def test_stream_survives_tool_round_then_final(tmp_path):
    """Regression: SimpleNamespace assistant msgs broke the post-tool round."""
    from agents.llm_client import coerce_chat_message

    cfg = {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "models": {"coordinator": {"provider": "fake", "model": "t"}},
    }
    tool_call = SimpleNamespace(
        function=SimpleNamespace(
            name="memory_remember",
            arguments={
                "content": "user is fine",
                "kind": "preference",
                "scope": "user",
            },
        )
    )
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "general"}'),
            _msg("", tool_calls=[tool_call]),
            _msg("Got it — I'll remember that."),
        ],
        stream_pieces=[""],
    )
    # Stub the tool so Agent can execute it.
    from agents import agent as agent_mod

    remembered: list[dict] = []

    def _remember(**kwargs):
        remembered.append(kwargs)
        return {"ok": True, "entry": kwargs}

    agent = Agent(cfg, _state(tmp_path), llm=fake, model="t")
    agent_mod.TOOLS = {**agent_mod.TOOLS, "memory_remember": _remember}
    deltas: list[str] = []
    answer = agent.ask(
        "remember that I'm fine",
        on_delta=deltas.append,
        on_clear_stream=lambda: None,
    )
    assert "remember" in answer.lower() or "Got it" in answer
    assert remembered
    # Post-extractor coordinator round must receive plain dicts.
    coord_msgs = fake.calls[1]["messages"]
    assert all(isinstance(m, dict) for m in coord_msgs)
    second_msgs = fake.calls[2]["messages"]
    assert all(isinstance(m, dict) for m in second_msgs)
    assert any(
        coerce_chat_message(m).get("role") == "assistant" for m in second_msgs
    )


def test_handle_user_text_no_speak_streams_to_bus(tmp_path, monkeypatch):
    from features.ui import events as events_mod

    test_bus = EventBus()
    monkeypatch.setattr(events_mod, "bus", test_bus)
    monkeypatch.setattr("features.session.text_turn.bus", test_bus)

    cfg = {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "models": {"coordinator": {"provider": "fake", "model": "t"}},
    }
    # "say hi briefly" is plainly not a store query → no extractor call.
    fake = FakeLLMClient(
        responses=[_msg("Sure thing.")],
        stream_pieces=["Sure ", "thing."],
    )
    agent = Agent(cfg, _state(tmp_path), llm=fake, model="t")
    router = IntentRouter()
    monkeypatch.setattr(router, "detect", MagicMock(return_value=None))

    spoken: list[str] = []
    monkeypatch.setattr(
        "features.session.text_turn.speak",
        lambda text, enabled=True: spoken.append(text) or True,
    )

    test_bus.set_session(True)
    test_bus.add_transcript("user", "say hi briefly")
    code, _greeted = handle_user_text(
        "say hi briefly",
        cfg=cfg,
        agent=agent,
        state=agent.state,
        router=router,
        speak_enabled=False,
        stream=True,
        greeted=False,
        execute_action=lambda *_a: 0,
    )
    assert code == 0
    assert spoken == []
    history = next(e for e in test_bus.snapshot() if e["type"] == "history")
    texts = [m["text"] for m in history["messages"] if m["role"] == "assistant"]
    assert texts[-1] == "Sure thing."


def test_credential_error_is_shown_and_the_next_turn_can_succeed(monkeypatch):
    test_bus = EventBus()
    monkeypatch.setattr("features.session.text_turn.bus", test_bus)
    agent = MagicMock()
    agent.ask.side_effect = [ModelCredentialsError(), "Cloud chat is working."]
    router = MagicMock()
    router.detect.return_value = None
    kwargs = {"cfg": {}, "agent": agent, "state": MagicMock(), "router": router}

    assert handle_user_text("Tell me a story.", **kwargs) == (2, False)
    assert handle_user_text("Try again, please.", **kwargs) == (0, False)

    history = next(e for e in test_bus.snapshot() if e["type"] == "history")
    texts = [m["text"] for m in history["messages"] if m["role"] == "assistant"]
    assert "unlock the Linux keyring" in texts[-2]
    assert "make config" in texts[-2]
    assert texts[-1] == "Cloud chat is working."
