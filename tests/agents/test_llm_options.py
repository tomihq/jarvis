"""Every call against the coordinator model must share one ``num_ctx``.

Live regression: the extractor (2048) → agent (16384) → narrator (2048)
sequence made Ollama reload llama3.1:8b twice per user turn (~2s each) and
drop the KV cache, so a trivial "I'm fine thanks" cost ~13s. Ollama keys the
loaded runner on context size; any divergence here is a reload.
"""

from __future__ import annotations

from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from agents.specialist import run_specialist
from config import CTX_LENGTH, MODEL_KEEP_ALIVE
from state.jarvis_state import JarvisState
from tools import reminder_tools, task_tools


def _msg(content: str, tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def _cfg() -> dict:
    return {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "models": {"coordinator": {"provider": "fake", "model": "t"}},
    }


def _state(tmp_path) -> JarvisState:
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )


def _assert_single_runner(calls: list[dict]) -> None:
    assert calls, "expected at least one LLM call"
    for call in calls:
        options = call["options"] or {}
        assert options.get("num_ctx") == CTX_LENGTH, (
            f"num_ctx={options.get('num_ctx')!r} != CTX_LENGTH={CTX_LENGTH}; "
            "a different context size forces an Ollama model reload"
        )
        assert call["keep_alive"] == MODEL_KEEP_ALIVE


def test_conversational_turn_uses_one_num_ctx(tmp_path):
    """Trivial chat: no extractor call at all, and the agent round uses CTX_LENGTH."""
    fake = FakeLLMClient(responses=[_msg("Glad you're good.")])
    agent = Agent(_cfg(), _state(tmp_path), llm=fake, model="t")
    answer = agent.ask("I'm fine thanks")
    assert answer == "Glad you're good."
    assert len(fake.calls) == 1, "small talk must not pay the extractor inference"
    assert fake.calls[0]["format"] is None
    _assert_single_runner(fake.calls)


def test_extractor_turn_shares_num_ctx(tmp_path):
    """When the gate lets the extractor run, it still shares CTX_LENGTH."""
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "general"}'),
            _msg("What time tomorrow?"),
        ]
    )
    agent = Agent(_cfg(), _state(tmp_path), llm=fake, model="t")
    agent.ask("remind me tomorrow")
    assert len(fake.calls) == 2
    assert fake.calls[0]["format"] == "json"
    _assert_single_runner(fake.calls)


def test_store_turn_extractor_and_narrator_share_num_ctx(tmp_path):
    """extractor → backend → narrator: both LLM calls share CTX_LENGTH."""
    state = _state(tmp_path)
    task_tools.tasks_propose_deadline(
        title="Talk to Claude",
        due_type="absolute",
        local_datetime="2026-10-07T17:00:00",
    )
    assert task_tools.tasks_confirm_pending()["ok"] is True
    assert reminder_tools.reminders_list()["count"] == 1

    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_reminders"}'),
            _msg('You have "Talk to Claude" at 17:00.'),
        ]
    )
    agent = Agent(_cfg(), state, llm=fake, model="t")
    agent.ask("Show my reminders")
    assert len(fake.calls) == 2
    assert fake.calls[0]["format"] == "json"
    _assert_single_runner(fake.calls)


def test_specialist_shares_num_ctx_with_coordinator():
    fake = FakeLLMClient(responses=[_msg("Use fmt.Errorf with %w")])
    result = run_specialist(
        role="code",
        brief="How do I wrap errors in Go?",
        cfg=_cfg(),
        tools={},
        llm=fake,
        model="t",
    )
    assert result["ok"] is True
    _assert_single_runner(fake.calls)
