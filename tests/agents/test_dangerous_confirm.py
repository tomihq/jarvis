"""Dangerous tool calls propose frozen args; yes applies them without the LLM."""

from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from state.jarvis_state import JarvisState


class _SkipStoreGate:
    def might_be_store_query(self, text: str) -> bool:
        return False


def _msg(content: str, tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def _call(name: str, **arguments):
    return SimpleNamespace(
        function=SimpleNamespace(name=name, arguments=arguments)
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


_CFG = {
    "user_name": "Tom",
    "calendar_timezone": "America/Argentina/Buenos_Aires",
    "home_city": "Buenos Aires",
    "models": {"coordinator": {"provider": "fake", "model": "t"}},
}


def test_computer_click_asks_then_host_confirms(tmp_path, monkeypatch):
    from agents import agent as agent_mod

    clicks: list[str] = []

    def _click(element_id: str) -> str:
        clicks.append(element_id)
        return "clicked"

    monkeypatch.setattr(
        agent_mod,
        "TOOLS",
        {**agent_mod.TOOLS, "computer_click": _click},
    )
    state = _state(tmp_path)
    fake = FakeLLMClient(
        responses=[
            _msg("", tool_calls=[_call("computer_click", element_id="play")]),
            _msg("this must not run"),
        ]
    )
    agent = Agent(
        _CFG,
        state,
        llm=fake,
        model="t",
        store_gate=_SkipStoreGate(),
    )
    ask = agent.ask("click play")
    assert clicks == []
    assert "play" in ask
    assert "Is that correct?" in ask
    assert len(fake.calls) == 1

    done = agent.ask("Yes")
    assert clicks == ["play"]
    assert len(fake.calls) == 1
    assert "Done" in done
    assert state.session.pending_confirmation is None


def test_computer_click_no_does_not_click(tmp_path, monkeypatch):
    from agents import agent as agent_mod

    clicks: list[str] = []

    def _click(element_id: str) -> str:
        clicks.append(element_id)
        return "clicked"

    monkeypatch.setattr(
        agent_mod,
        "TOOLS",
        {**agent_mod.TOOLS, "computer_click": _click},
    )
    state = _state(tmp_path)
    fake = FakeLLMClient(
        responses=[
            _msg("", tool_calls=[_call("computer_click", element_id="play")]),
        ]
    )
    agent = Agent(
        _CFG,
        state,
        llm=fake,
        model="t",
        store_gate=_SkipStoreGate(),
    )
    agent.ask("click play")
    answer = agent.ask("No")
    assert clicks == []
    assert "won't" in answer.lower()
    assert state.session.pending_confirmation is None
