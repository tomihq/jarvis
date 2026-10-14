"""Bare yes/no on a pending proposal: the host confirms frozen args.

The LLM must not see the confirmation turn. Live failure this encodes:
user said "Yes" → model got another round and hallucinated a follow-up
propose that masked the Done with an error.
"""

from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from state.jarvis_state import JarvisState
from tools import reminder_tools, task_tools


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


def test_bare_yes_closes_turn_after_confirm(tmp_path):
    state = _state(tmp_path)
    proposed = task_tools.reminders_propose(
        message="See Resident Evil with Thomy",
        due_type="absolute",
        local_datetime="2026-10-15T21:00:00",
    )
    assert proposed["proposed"] is True
    frozen = dict(state.session.pending_confirmation["args"])

    fake = FakeLLMClient(
        responses=[
            _msg("this must not run"),
        ],
    )
    agent = Agent(_CFG, state, llm=fake, model="t")
    answer = agent.ask("Yes")

    assert fake.calls == []
    assert answer.startswith("Done")
    assert "See Resident Evil with Thomy" in answer
    jobs = reminder_tools.reminders_list()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["fire_at"] == frozen["due_utc"]
    assert state.session.pending_confirmation is None


def test_yes_with_more_intent_keeps_model_round(tmp_path, monkeypatch):
    """'Yes, and also …' is not bare: the model continues after confirm."""
    from agents import agent as agent_mod

    state = _state(tmp_path)
    state.session.set_pending_confirmation(
        {
            "kind": "reminder",
            "message": "Call John",
            "ask": "I'll remind you at 09:00. Is that correct?",
            "source_user_text": "remind me to call John at 9",
        }
    )

    def _confirm(**kwargs):
        return {
            "ok": True,
            "confirmed": True,
            "kind": "reminder",
            "local_label": "October 15, 2026 at 09:00",
            "job": {
                "fire_at": "2026-10-15T12:00:00Z",
                "payload": {"message": "Call John"},
            },
        }

    monkeypatch.setattr(
        agent_mod,
        "TOOLS",
        {**agent_mod.TOOLS, "tasks_confirm_pending": _confirm},
    )
    fake = FakeLLMClient(
        responses=[
            _msg("", tool_calls=[_call("tasks_confirm_pending")]),
            _msg("Done. What time should I remind you about the milk?"),
        ],
    )
    agent = Agent(_CFG, state, llm=fake, model="t")

    agent.ask("Yes, and also remind me to buy milk")

    assert len(fake.calls) == 2
