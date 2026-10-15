"""Extractor → backend → narrator. LLM never touches the store."""

from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from agents.store_extractor import EXTRACTOR_TEMPERATURE, StorePlan
from agents.store_narrator import host_store_speech
from agents.tool_grounding import reminders_cancel_confirmation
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
    assert result["proposed"] is True
    assert result["deleted_count"] == 0
    assert reminder_tools.reminders_list()["count"] == 3
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["deleted_titles"] == ["Go to class", "Go to class"]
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
    assert "Is that correct?" in answer
    assert reminder_tools.reminders_list()["count"] == 3
    done = agent.ask("Yes")
    # Success speech lists remaining only (deleted titles were in the ask).
    assert "Go to class" not in done
    assert "Talk to Claude" in done
    assert "Still pending" in done
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"
    assert fake.calls[0]["options"]["temperature"] == EXTRACTOR_TEMPERATURE
    assert fake.calls[0]["format"] == "json"
    assert fake.calls[0]["tools"] is None
    roles = [m.get("role") for m in fake.calls[0]["messages"]]
    assert roles == ["system", "user"]
    # Propose ask is host-owned; yes/no does not call the model.
    assert len(fake.calls) == 1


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


def _seed_two_days() -> None:
    """A standalone reminder today, a dated task tomorrow, an old open task."""
    set_turn_user_text("at 17:30")
    try:
        task_tools.reminders_propose(
            message="You need to prepare to go to college",
            due_type="absolute",
            local_datetime="2026-10-14T17:30:00",
        )
        assert task_tools.tasks_confirm_pending()["ok"] is True
    finally:
        clear_turn_user_text()
    _confirm("See Resident Evil with Thomy", "2026-10-15T21:00:00")
    _confirm("Call Natalia", "2026-09-28T09:00:00")


def test_what_do_i_have_today_is_a_day_view_not_the_whole_store(tmp_path):
    """Live bug: "What I've to do today?" → 28 open tasks since September.
    "Do I need to go to college today?" → every pending reminder. The
    extractor now names the day; the host filters both stores by it."""
    _bind(tmp_path)
    _seed_two_days()
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_tasks", "local_date": "2026-10-14"}'),
            _msg("You have 28 open tasks."),
        ]
    )
    agent = _agent(tmp_path, fake)
    answer = agent.ask("What I've to do today?")
    assert "prepare to go to college" in answer
    assert "17:30" in answer
    assert "Resident Evil" not in answer
    assert "Natalia" not in answer
    assert "28" not in answer
    # The extractor is told today's date so "today" can become a date.
    extractor_user = fake.calls[0]["messages"][-1]["content"]
    assert extractor_user.startswith("Today is ")
    assert "What I've to do today?" in extractor_user


def test_day_view_merges_tasks_and_reminders_sorted(tmp_path):
    _bind(tmp_path)
    _seed_two_days()
    set_turn_user_text("at 9")
    try:
        task_tools.reminders_propose(
            message="Take the pills",
            due_type="absolute",
            local_datetime="2026-10-15T09:00:00",
        )
        assert task_tools.tasks_confirm_pending()["ok"] is True
    finally:
        clear_turn_user_text()
    result = execute_store_plan(
        intent="list_reminders",
        local_date="2026-10-15",
        user_text="anything tomorrow?",
    )
    assert result["action"] == "list_day"
    assert [i["title"] for i in result["items"]] == [
        "Take the pills",
        "See Resident Evil with Thomy",
    ]
    assert [i["clock"] for i in result["items"]] == ["09:00", "21:00"]
    # The task's own reminder is not repeated as a second item.
    assert result["count"] == 2
    spoken = host_store_speech(StorePlan(intent="list_reminders"), result)
    assert spoken.startswith("For ")
    assert '"Take the pills" at 09:00' in spoken
    assert '"See Resident Evil with Thomy" at 21:00' in spoken


def test_day_view_empty_day(tmp_path):
    _bind(tmp_path)
    _seed_two_days()
    result = execute_store_plan(
        intent="list_tasks",
        local_date="2027-03-20",
        user_text="what about the 20th",
    )
    assert result["count"] == 0
    spoken = host_store_speech(StorePlan(intent="list_tasks"), result)
    assert spoken == "Nothing scheduled for March 20, 2027."


def test_invalid_local_date_is_rejected_not_guessed(tmp_path):
    _bind(tmp_path)
    assert task_tools.tasks_list(local_date="today")["ok"] is False
    assert reminder_tools.reminders_list(local_date="14/10")["ok"] is False
    from agents.store_extractor import parse_store_plan

    plan = parse_store_plan(
        '{"intent": "list_tasks", "local_date": "tomorrow"}',
        user_text="what do I have tomorrow",
    )
    assert plan.intent == "list_tasks"
    assert plan.local_date is None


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
    assert reminder_tools.reminders_list()["count"] == 2
    agent.ask("Yes")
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
    assert result["proposed"] is True
    assert reminder_tools.reminders_list()["count"] == 2
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["count"] == len(class_ids)
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"


def test_lifetime_pending_lists_titles_not_a_count(tmp_path):
    """Live bug: 'Tell my pending tasks' → 'still 28, no change' with no titles."""
    _bind(tmp_path)
    _confirm("Call Natalia", "2026-09-28T09:00:00")
    _confirm("Write the report", "2026-09-15T10:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_tasks"}'),
            _msg(
                "Your pending tasks remain the same, there is no change. "
                "There are still 28 tasks."
            ),
        ]
    )
    agent = _agent(tmp_path, fake)
    answer = agent.ask("Tell my pending tasks (lifetime)")
    assert "Call Natalia" in answer
    assert "Write the report" in answer
    assert "no change" not in answer
    assert "still 28" not in answer
    assert "2 open tasks" in answer
    assert len(fake.calls) == 1


def test_list_those_after_lifetime_pending_is_not_today(tmp_path):
    """Live bug: 28 pending (lifetime) → 'List those' → 'Nothing scheduled for today.'"""
    _bind(tmp_path)
    _confirm("Call Natalia", "2026-09-28T09:00:00")
    _confirm("Write the report", "2026-09-15T10:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_tasks"}'),
            _msg('{"intent": "list_tasks", "local_date": "2026-10-14"}'),
        ]
    )
    agent = _agent(tmp_path, fake)
    first = agent.ask("Tell my pending tasks (lifetime)")
    assert "Call Natalia" in first
    answer = agent.ask("List those")
    assert "Nothing scheduled" not in answer
    assert "Call Natalia" in answer
    assert "Write the report" in answer
    # Follow-up inherits scope — no second extractor round.
    assert len(fake.calls) == 1


def test_list_those_after_today_stays_on_today(tmp_path):
    """Inheriting must not dump the whole store after a day-scoped list."""
    _bind(tmp_path)
    _seed_two_days()
    fake = FakeLLMClient(
        responses=[
            _msg('{"intent": "list_tasks", "local_date": "2026-10-14"}'),
            _msg('{"intent": "list_tasks"}'),
        ]
    )
    agent = _agent(tmp_path, fake)
    agent.ask("What I've to do today?")
    answer = agent.ask("List those")
    assert "prepare to go to college" in answer
    assert "Natalia" not in answer
    assert "Resident Evil" not in answer
    assert len(fake.calls) == 1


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
        assert "Is that correct?" in spoken
        assert reminder_tools.reminders_list()["count"] == 2
    finally:
        clear_turn_user_text()


def test_delete_success_speech_lists_remaining_only():
    """Ask already named deletions — confirm reply must not re-list them."""
    spoken = reminders_cancel_confirmation(
        {
            "ok": True,
            "kind": "delete_tasks",
            "deleted_titles": [f"Task {i}" for i in range(27)],
            "cancelled_jobs": [],
            "remaining": [],
            "remaining_tasks": [{"title": "call mom today at 9pm"}],
        }
    )
    assert spoken == 'Done. Still pending: "call mom today at 9pm".'
    assert "Task 0" not in spoken

    cleared = reminders_cancel_confirmation(
        {
            "ok": True,
            "kind": "delete_reminders",
            "deleted_titles": ["Go to class", "Buy gifts"],
            "cancelled_jobs": [{"title": "Go to class"}],
            "remaining": [],
        }
    )
    assert cleared == "Done. You don't have any pending reminders now."
    assert "Go to class" not in cleared
    assert "Buy gifts" not in cleared
