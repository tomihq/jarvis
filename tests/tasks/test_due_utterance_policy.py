"""Host due policy: later today asks when; cancel except keeps the store."""

from agents.tool_grounding import (
    TASKS_RULE,
    default_grounding,
    tasks_propose_confirmation,
)
from state.due_utterance_policy import (
    CODE_TIME_UNKNOWN,
    TIME_ASK_FALLBACK,
    authorize_dated_propose,
    except_keep_from_utterance,
    utterance_time_is_unknown,
)
from state.jarvis_state import JarvisState
from tools import reminder_tools, task_tools
from tools.turn_context import clear_turn_user_text, set_turn_user_text


def test_later_today_is_time_unknown():
    assert utterance_time_is_unknown("remind me to talk to Claude later today")
    assert utterance_time_is_unknown("Remind me tomorrow")
    assert not utterance_time_is_unknown("remind me tomorrow at 9")
    assert not utterance_time_is_unknown("remind me in 10 minutes")
    d = authorize_dated_propose("Jarvis, remind me to talk to Claude later today")
    assert d.ok is False
    assert d.code == CODE_TIME_UNKNOWN
    assert d.ask == "What time later today?"


def test_propose_later_today_asks_even_if_model_invents_clock(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    set_turn_user_text("Jarvis, remind me to talk to Claude later today")
    try:
        result = task_tools.tasks_propose_deadline(
            title="Talk to Claude",
            due_type="absolute",
            local_datetime="2026-10-07T17:00:00",
        )
        assert result["ok"] is False
        assert result["code"] == CODE_TIME_UNKNOWN
        assert result["ask"] == "What time later today?"
        spoken = tasks_propose_confirmation(result)
        assert spoken == "What time later today?"
        assert "local_datetime" not in (spoken or "")
    finally:
        clear_turn_user_text()


def test_missing_local_datetime_speaks_ask_not_schema():
    spoken = tasks_propose_confirmation(
        {
            "ok": False,
            "error": "due_type=absolute requires local_datetime",
        }
    )
    assert spoken == TIME_ASK_FALLBACK
    assert "due_type" not in (spoken or "")


def test_except_keep_from_utterance():
    assert (
        except_keep_from_utterance(
            "Remove every of these except Talk to claude"
        )
        == "Talk to claude"
    )


def _bind(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )


def _confirm(title: str, when: str) -> None:
    task_tools.tasks_propose_deadline(
        title=title,
        due_type="absolute",
        local_datetime=when,
    )
    assert task_tools.tasks_confirm_pending()["ok"] is True


def test_cancel_except_keeps_named_reminder(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("Remove every of these except Talk to claude")
    try:
        # Live failure: model passed all_pending=True and invented leftovers.
        result = reminder_tools.reminders_cancel(all_pending=True)
        assert result["ok"] is True
        remaining_titles = {j["title"] for j in result["remaining"]}
        cancelled_titles = {j["title"] for j in result["cancelled_jobs"]}
        assert remaining_titles == {"Talk to Claude"}
        assert "Go to class" in cancelled_titles
        assert reminder_tools.reminders_list()["count"] == 1
        assert reminder_tools.reminders_list()["jobs"][0]["title"] == (
            "Talk to Claude"
        )
    finally:
        clear_turn_user_text()


def test_cancel_confirmer_speaks_store_not_invented_titles(tmp_path):
    _bind(tmp_path)
    _confirm("Go to class", "2026-10-08T17:00:00")
    _confirm("Talk to Claude", "2026-10-07T17:00:00")
    set_turn_user_text("Remove every of these except Talk to claude")
    try:
        result = reminder_tools.reminders_cancel(all_pending=True)
        grounding = default_grounding(set(TASKS_RULE.tools))
        grounding.observe("reminders_cancel", result)
        verdict = grounding.review(
            'I removed the reminders for "Go to class" and "Buy gifts". '
            'The reminder "Talk to Claude" remains.',
            tools_used={"reminders_cancel"},
        )
        assert "Buy gifts" not in verdict.answer
        assert "Talk to Claude" in verdict.answer
        assert "Go to class" in verdict.answer
        assert "still pending" in verdict.answer.lower()
    finally:
        clear_turn_user_text()
