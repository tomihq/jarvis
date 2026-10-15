"""CRUD mutations propose frozen args; yes/no never goes through the LLM."""

from datetime import date, timedelta
from types import SimpleNamespace

from agents.agent import Agent
from agents.llm_client import FakeLLMClient
from state.confirm_args import args_fingerprint, verify_args
from state.jarvis_state import JarvisState
from state.store_ops import execute_store_plan
from tools import reminder_tools, task_tools
from tools.datetime_convert import get_current_datetime_payload
from tools.turn_context import clear_turn_user_text, set_turn_user_text


def _msg(content: str):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=None)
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


def _seed_dated(title: str, when: str) -> None:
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


def test_delete_proposes_without_mutating(tmp_path):
    _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    _seed_dated("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("Remove every of these except Talk to Claude")
    try:
        result = reminder_tools.reminders_cancel(all_pending=True)
    finally:
        clear_turn_user_text()
    assert result["ok"] is True
    assert result["proposed"] is True
    assert "Go to class" in result["ask"]
    assert "Talk to Claude" in result["ask"]
    assert "Is that correct?" in result["ask"]
    assert reminder_tools.reminders_list()["count"] == 2
    args, err = verify_args(result["pending"])
    assert err is None
    assert args["titles"] == ["Go to class"]
    assert args["keep_titles"] == ["Talk to Claude"]
    assert args["job_ids"]


def test_confirm_applies_frozen_ids_and_ignores_kwargs(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    _seed_dated("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("Remove every of these except Talk to Claude")
    try:
        reminder_tools.reminders_cancel(all_pending=True)
    finally:
        clear_turn_user_text()
    frozen = dict(state.session.pending_confirmation["args"])
    fingerprint = state.session.pending_confirmation["args_fingerprint"]
    assert fingerprint == args_fingerprint(frozen)

    confirmed = task_tools.tasks_confirm_pending(
        job_ids="not-the-frozen-id",
        all_pending=True,
        message_contains="Talk to Claude",
    )
    assert confirmed["ok"] is True
    assert confirmed["confirmed"] is True
    assert confirmed["args"]["job_ids"] == frozen["job_ids"]
    assert confirmed["args_fingerprint"] == fingerprint
    titles = {j["title"] for j in reminder_tools.reminders_list()["jobs"]}
    assert titles == {"Talk to Claude"}
    assert confirmed["deleted_titles"] == ["Go to class"]
    assert state.session.pending_confirmation is None


def test_reject_is_for_those_same_args(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    _seed_dated("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("cancel all reminders")
    try:
        proposed = reminder_tools.reminders_cancel(all_pending=True)
    finally:
        clear_turn_user_text()
    frozen_ids = list(proposed["pending"]["args"]["job_ids"])
    assert len(frozen_ids) == 2
    discarded = task_tools.tasks_discard_pending()
    assert discarded["ok"] is True
    assert state.session.pending_confirmation is None
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 2
    assert {j["id"] for j in listed["jobs"]} == set(frozen_ids)


def test_tampered_args_are_refused(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    reminder_tools.reminders_cancel(all_pending=True)
    pending = {
        k: v
        for k, v in state.session.pending_confirmation.items()
        if k != "action_id"
    }
    pending["args"] = {
        **pending["args"],
        "job_ids": ["00000000-0000-0000-0000-000000000000"],
    }
    state.session.set_pending_confirmation(pending)
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is False
    assert "match" in str(confirmed.get("error") or "").lower()
    assert reminder_tools.reminders_list()["count"] == 1


def test_remove_all_tasks_does_not_delete_standalone_reminders(tmp_path):
    _bind(tmp_path)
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
    _seed_dated("See Resident Evil with Thomy", "2026-10-15T21:00:00")

    set_turn_user_text("Remove all teh tasks")
    try:
        result = task_tools.tasks_cancel(all_open=True)
    finally:
        clear_turn_user_text()
    assert result["ok"] is True
    assert result["proposed"] is True
    assert "Resident Evil" in result["ask"]
    assert "college" not in result["ask"].lower()
    assert reminder_tools.reminders_list()["count"] == 2
    assert task_tools.tasks_list()["count"] == 1

    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert task_tools.tasks_list()["count"] == 0
    jobs = reminder_tools.reminders_list()["jobs"]
    assert len(jobs) == 1
    assert "college" in jobs[0]["title"].lower()


def test_except_today_tasks_keeps_today(tmp_path):
    _bind(tmp_path)
    clock = get_current_datetime_payload(task_tools.user_timezone())
    today = str(clock["local"])[:10]
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()
    _seed_dated("Today task", f"{today}T09:00:00")
    _seed_dated("Tomorrow task", f"{tomorrow}T09:00:00")
    set_turn_user_text("Remove ALL the TASKS except the TODAY TASKS.")
    try:
        result = execute_store_plan(
            intent="delete_tasks_except",
            keep_title=None,
            keep_today=True,
            user_text="Remove ALL the TASKS except the TODAY TASKS.",
        )
    finally:
        clear_turn_user_text()
    assert result["proposed"] is True
    assert "Tomorrow task" in result["ask"]
    assert "Today task" in result["ask"]
    assert task_tools.tasks_list()["count"] == 2
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    left = {t["title"] for t in task_tools.tasks_list()["tasks"]}
    assert left == {"Today task"}


def test_bare_yes_skips_llm(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    reminder_tools.reminders_cancel(all_pending=True)
    fake = FakeLLMClient(responses=[_msg("this must not run")])
    agent = Agent(_cfg(), state, llm=fake, model="t")
    answer = agent.ask("Yes")
    assert fake.calls == []
    assert "Go to class" not in answer
    assert "don't have any pending" in answer.lower()
    assert reminder_tools.reminders_list()["count"] == 0
    assert state.session.pending_confirmation is None


def test_bare_no_skips_llm_and_keeps_items(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    reminder_tools.reminders_cancel(all_pending=True)
    fake = FakeLLMClient(responses=[_msg("this must not run")])
    agent = Agent(_cfg(), state, llm=fake, model="t")
    answer = agent.ask("No")
    assert fake.calls == []
    assert "won't delete" in answer.lower()
    assert reminder_tools.reminders_list()["count"] == 1
    assert state.session.pending_confirmation is None


def test_agent_delete_except_lists_then_confirms(tmp_path):
    state = _bind(tmp_path)
    _seed_dated("Go to class", "2026-10-08T17:00:00")
    _seed_dated("Talk to Claude", "2026-10-07T17:00:00")
    fake = FakeLLMClient(
        responses=[
            _msg(
                '{"intent": "delete_reminders_except",'
                ' "keep_title": "Talk to Claude"}'
            ),
            _msg("this must not run"),
        ]
    )
    agent = Agent(_cfg(), state, llm=fake, model="t")
    ask = agent.ask("Remove every of these except Talk to Claude")
    assert "Is that correct?" in ask
    assert "Go to class" in ask
    assert reminder_tools.reminders_list()["count"] == 2
    done = agent.ask("Yes")
    assert "Go to class" not in done
    assert "Talk to Claude" in done
    assert "Still pending" in done
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Talk to Claude"
    assert fake.calls[0]["format"] == "json"
    assert len(fake.calls) == 1


def test_undated_create_and_complete_need_confirm(tmp_path):
    _bind(tmp_path)
    created = task_tools.tasks_create("Study Algebra")
    assert created["proposed"] is True
    assert task_tools.tasks_list()["count"] == 0
    assert task_tools.tasks_confirm_pending()["ok"] is True
    assert task_tools.tasks_list()["count"] == 1
    done = task_tools.tasks_complete(title_contains="Algebra")
    assert done["proposed"] is True
    assert task_tools.tasks_list()["tasks"][0]["status"] == "open"
    assert task_tools.tasks_confirm_pending()["ok"] is True
    assert task_tools.tasks_list()["count"] == 0
