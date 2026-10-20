"""Host due policy: later today asks when; cancel except keeps the store."""

from agents.tool_grounding import (
    CLOCK_SHAPE_FALLBACK,
    TASKS_RULE,
    default_grounding,
    tasks_propose_confirmation,
)
from state.due_utterance_policy import (
    CODE_CLOCK_GIVEN,
    CODE_TIME_UNKNOWN,
    TIME_ASK_FALLBACK,
    authorize_dated_propose,
    authorize_due_shape,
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


def test_stated_clock_rejects_relative_due():
    """Live bug: "9pm" → model sent relative 1 day → "tomorrow at 15:14"."""
    for text in ("9pm", "No. It's 9pm", "tomorrow at 21:00", "a las 9"):
        d = authorize_due_shape(text, "relative")
        assert d.ok is False, text
        assert d.code == CODE_CLOCK_GIVEN
        assert "absolute" in (d.error or "")
        assert authorize_due_shape(text, "absolute").ok is True, text
    # Offsets are what relative is for; day-parts have no clock to honour.
    for text in ("in 10 minutes", "en 2 horas", "tomorrow night", "yes"):
        assert authorize_due_shape(text, "relative").ok is True, text


def test_propose_relative_for_stated_clock_is_rejected_then_absolute_ok(
    tmp_path,
):
    _bind(tmp_path)
    set_turn_user_text("9pm")
    try:
        bad = reminder_tools.reminders_propose(
            message="Go to the cinema with Thomy",
            due_type="relative",
            relative_amount=1,
            relative_unit="days",
        )
        assert bad["ok"] is False
        assert bad["code"] == CODE_CLOCK_GIVEN
        assert "ask" not in bad  # model-facing, not a question for the user
        assert task_tools._session_mem().pending_confirmation is None
        # The user never hears the contract text.
        spoken = tasks_propose_confirmation(bad)
        assert spoken == CLOCK_SHAPE_FALLBACK
        assert "relative" not in (spoken or "")

        good = reminder_tools.reminders_propose(
            message="Go to the cinema with Thomy",
            due_type="absolute",
            local_datetime="2026-10-15T21:00:00",
        )
        assert good["ok"] is True
        assert good["local_label"].endswith("21:00")
    finally:
        clear_turn_user_text()


def test_revise_relative_for_stated_clock_is_rejected(tmp_path):
    """Second half of the live bug: 'No. It's 9pm' → revise relative 24h."""
    _bind(tmp_path)
    set_turn_user_text("tomorrow at 9pm")
    try:
        first = task_tools.reminders_propose(
            message="Go to the cinema with Thomy",
            due_type="absolute",
            local_datetime="2026-10-15T20:00:00",
        )
        assert first["ok"] is True
    finally:
        clear_turn_user_text()
    set_turn_user_text("No. It's 9pm")
    try:
        bad = task_tools.tasks_revise_pending(
            due_type="relative",
            relative_amount=24,
            relative_unit="hours",
        )
        assert bad["ok"] is False
        assert bad["code"] == CODE_CLOCK_GIVEN
        # Active proposal untouched.
        pending = task_tools._session_mem().pending_confirmation
        assert pending["local_datetime"] == "2026-10-15T20:00:00"

        good = task_tools.tasks_revise_pending(
            due_type="absolute",
            local_datetime="2026-10-15T21:00:00",
        )
        assert good["ok"] is True
        assert good["local_label"].endswith("21:00")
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


def test_tasks_create_due_type_routes_to_propose(tmp_path):
    """Live failure: tasks_create(due_type=...) TypeError leaked to TTS.

    Fixture is an explicit remind request — not study-help conversation.
    """
    _bind(tmp_path)
    set_turn_user_text("Remind me tomorrow at 9 to call John")
    try:
        result = task_tools.tasks_create(
            "Call John",
            due_type="absolute",
            local_datetime="2026-10-21T09:00:00",
        )
        assert result["ok"] is True
        assert result["proposed"] is True
        spoken = tasks_propose_confirmation(result)
        assert "John" in (spoken or "")
        assert "due_type" not in (spoken or "")
        assert "unexpected keyword" not in (spoken or "")
    finally:
        clear_turn_user_text()


def test_tasks_create_due_type_routes_to_revise(tmp_path):
    _bind(tmp_path)
    set_turn_user_text("Remind me tomorrow at 9 to call John")
    try:
        first = task_tools.tasks_propose_deadline(
            title="Call John",
            due_type="absolute",
            local_datetime="2026-10-21T09:00:00",
        )
        assert first["ok"] is True
    finally:
        clear_turn_user_text()
    set_turn_user_text("No, make it 10")
    try:
        revised = task_tools.tasks_create(
            "Call John",
            due_type="absolute",
            local_datetime="2026-10-21T10:00:00",
        )
        assert revised["ok"] is True
        assert revised["proposed"] is True
        assert "10:00" in (revised.get("local_label") or "")
    finally:
        clear_turn_user_text()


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
        assert result["proposed"] is True
        assert reminder_tools.reminders_list()["count"] == 2
        confirmed = task_tools.tasks_confirm_pending()
        remaining_titles = {j["title"] for j in confirmed["remaining"]}
        cancelled_titles = {j["title"] for j in confirmed["cancelled_jobs"]}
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
        assert "Is that correct?" in verdict.answer
    finally:
        clear_turn_user_text()
