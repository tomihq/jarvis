"""Bare yes/no on a pending proposal: the host closes the turn after the
confirm/discard tool succeeds instead of handing the model another round.

Live failure this encodes: user said "Yes" → tasks_confirm_pending ok →
the model got one more round and called
tasks_propose_deadline(task_id=None, ...) → TypeError → grounding spoke
"Couldn't prepare that: ... unexpected keyword argument 'task_id'" even
though the reminder had been scheduled.
"""

from types import SimpleNamespace

from agents import agent as agent_mod
from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from state.jarvis_state import JarvisState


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


def test_bare_yes_closes_turn_after_confirm(tmp_path, monkeypatch):
    state = _state(tmp_path)
    state.session.set_pending_confirmation(
        {
            "kind": "reminder",
            "message": "See Resident Evil with Thomy",
            "local_label": "October 15, 2026 at 21:00",
            "ask": (
                "I'll remind you on October 15, 2026 at 21:00 your local "
                "time. Is that correct?"
            ),
            "source_user_text": (
                'Could you add: "See Resident Evil with Thomy" at '
                "tomorrow night?"
            ),
        }
    )

    confirmed: list[dict] = []
    proposed: list[dict] = []

    def _confirm(**kwargs):
        confirmed.append(kwargs)
        return {
            "ok": True,
            "confirmed": True,
            "local_label": "October 15, 2026 at 21:00",
            "job": {
                "fire_at": "2026-10-16T00:00:00Z",
                "payload": {"message": "See Resident Evil with Thomy"},
            },
        }

    def _propose(**kwargs):
        proposed.append(kwargs)
        raise AssertionError("model must not get a round after the confirm")

    monkeypatch.setattr(
        agent_mod,
        "TOOLS",
        {
            **agent_mod.TOOLS,
            "tasks_confirm_pending": _confirm,
            "tasks_propose_deadline": _propose,
        },
    )

    fake = FakeLLMClient(
        responses=[
            _msg("", tool_calls=[_call("tasks_confirm_pending")]),
            # What the live model did next — must never be reached.
            _msg(
                "",
                tool_calls=[
                    _call(
                        "tasks_propose_deadline",
                        due_type="absolute",
                        local_datetime="2026-10-16T21:00:00",
                        message="See Resident Evil with Tom",
                        task_id=None,
                    )
                ],
            ),
            _msg("There is no task id provided."),
        ],
    )
    agent = Agent(_CFG, state, llm=fake, model="t")

    answer = agent.ask("Yes")

    assert confirmed == [{}]
    assert proposed == []
    assert len(fake.calls) == 1
    assert answer.startswith("Done")
    assert "See Resident Evil with Thomy" in answer
    assert "unexpected keyword" not in answer


def test_yes_with_more_intent_keeps_model_round(tmp_path, monkeypatch):
    """'Yes, and also …' is not bare: the model continues after confirm."""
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
