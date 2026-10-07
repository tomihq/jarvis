"""Extractor → backend → narrator. LLM never touches the store."""

from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from agents.store_extractor import EXTRACTOR_TEMPERATURE, StorePlan
from agents.store_narrator import NARRATOR_TEMPERATURE, host_store_speech
from state.jarvis_state import JarvisState
from state.store_ops import execute_store_plan
from tools import reminder_tools, task_tools
from tools.turn_context import clear_turn_user_text, set_turn_user_text


def _msg(content: str, tool_calls=None):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=tool_calls)
    )


def _bind(tmp_path) -> JarvisState:
    return JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )


def _confirm(title: str, when: str) -> None:
    task_tools.tasks_propose_deadline(
        title=title,
        due_type="absolute",
        local_datetime=when,
    )
    assert task_tools.tasks_confirm_pending()["ok"] is True


def _cfg() -> dict:
    return {
        "user_name": "Tom",
        "calendar_timezone": "America/Argentina/Buenos_Aires",
        "home_city": "Buenos Aires",
        "models": {"coordinator": {"provider": "fake", "model": "t"}},
    }


def _agent(tmp_path, fake) -> Agent:
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )
    return Agent(_cfg(), state, llm=fake, model="t")


def test_invented_keep_title_does_not_mutate(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    result = execute_store_plan(
        intent="delete_reminders_except",
        keep_title="Buy gifts",
        user_text="cancel those reminders",
    )
    assert result["ok"] is False
    assert result.get("code") == "except_not_found"
    assert result["deleted_count"] == 0
    assert reminder_tools.reminders_list()["count"] == 2


def test_backend_except_keep_cancels_duplicates(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    result = execute_store_plan(
        intent="delete_reminders_except",
        keep_title="Talk to Claude",
        user_text="Remove every of these except Talk to Claude",
    )
    assert result["ok"] is True
    assert result["deleted_count"] == 2
    assert result["deleted_titles"] == ["Go to class", "Go to class"]
    remaining = {row["title"] for row in result["remaining_reminders"]}
    assert remaining == {"Talk to Claude"}
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"


def test_screenshot_agent_path(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg(
                '{"intent": "delete_reminders_except",'
                ' "keep_title": "Talk to Claude"}'
            ),
            _msg(
                'I removed the reminders for "Go to class" and "Buy gifts". '
                'The reminder "Talk to Claude" remains.'
            ),
        ]
    )
    agent = _agent(tmp_path, fake)
    answer = agent.ask("Remove every of these except Talk to Claude")
    assert "Buy gifts" not in answer
    assert "Talk to Claude" in answer
    assert "Go to class" in answer
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"
    assert fake.calls[0]["options"]["temperature"] == EXTRACTOR_TEMPERATURE
    assert fake.calls[0]["format"] == "json"
    assert fake.calls[0]["tools"] is None
    assert fake.calls[1]["options"]["temperature"] == NARRATOR_TEMPERATURE
    assert fake.calls[1]["tools"] is None
    roles = [m.get("role") for m in fake.calls[0]["messages"]]
    assert roles == ["system", "user"]


def test_list_reminders_skips_coordinator_tools(tmp_path):
    _bind(tmp_path)
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_reminders"}'),
            _msg('You have "Buy gifts" tomorrow.'),
        ]
    )
    agent = _agent(tmp_path, fake)
    answer = agent.ask("Show my reminders")
    assert "Buy gifts" not in answer
    assert "Talk to Claude" in answer
    assert fake.calls[0]["format"] == "json"
    assert all(call["tools"] is None for call in fake.calls)


def test_json_buy_gifts_yields_to_utterance_except(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg(
                '{"intent": "delete_reminders_except",'
                ' "keep_title": "Buy gifts"}'
            ),
            _msg("Done."),
        ]
    )
    agent = _agent(tmp_path, fake)
    agent.ask("Remove every of these except Talk to Claude")
    listed = reminder_tools.reminders_list()
    titles = {j["title"] for j in listed["jobs"]}
    assert titles == {"Talk to Claude"}


def test_pending_confirmation_skips_extractor(tmp_path):
    state = _bind(tmp_path)
    state.session.set_pending_confirmation(
        {
            "title": "Talk to Claude",
            "ask": "Set Talk to Claude for 17:00?",
            "local_label": "17:00",
        }
    )
    fake = FakeLLMClient(responses=[_msg("Two plus two is four.")])
    agent = Agent(_cfg(), state, llm=fake, model="t")
    answer = agent.ask("what's 2+2")
    assert answer
    assert fake.calls[0]["format"] is None
    assert fake.calls[0]["stream"] is False


def test_remind_me_tomorrow_is_general(tmp_path):
    _bind(tmp_path)
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "general"}'),
            _msg("What time tomorrow?"),
        ]
    )
    agent = _agent(tmp_path, fake)
    answer = agent.ask("remind me tomorrow")
    assert answer
    assert reminder_tools.reminders_list()["count"] == 0


def test_job_ids_batch_cancel(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    jobs = reminder_tools.reminders_list()["jobs"]
    class_ids = [j["id"] for j in jobs if j["title"] == "Go to class"]
    assert class_ids
    result = reminder_tools.reminders_cancel(job_ids=",".join(class_ids))
    assert result["ok"] is True
    assert result["count"] == len(class_ids)
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"


def test_host_speech_uses_remaining(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("Remove every of these except Talk to Claude")
    try:
        result = execute_store_plan(
            intent="delete_reminders_except",
            keep_title="Talk to Claude",
            user_text="Remove every of these except Talk to Claude",
        )
        spoken = host_store_speech(
            StorePlan(intent="delete_reminders_except"),
            result,
        )
        assert "Buy gifts" not in spoken
        assert "Talk to Claude" in spoken
    finally:
        clear_turn_user_text()
