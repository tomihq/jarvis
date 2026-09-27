"""Grounding for task / reminder claims and embedded prose tool calls."""

from agents.tool_grounding import (
    TASKS_RULE,
    ToolGrounding,
    default_grounding,
)


def test_claims_reminder_promise():
    assert TASKS_RULE.claims(
        "I'll remind you to go running in two hours."
    )
    assert TASKS_RULE.claims(
        "I'll set a reminder for you to talk to Natalia tomorrow morning."
    )
    assert TASKS_RULE.claims(
        "I'll create a reminder for you to talk to Natalia at 9am tomorrow."
    )
    assert TASKS_RULE.claims(
        "I've scheduled a reminder for 19:00."
    )
    assert TASKS_RULE.claims("Te aviso a las 18.")
    assert TASKS_RULE.claims(
        "Voy a crear un recordatorio para hablar con Natalia."
    )
    assert not TASKS_RULE.claims("What can I help with?")
    assert not TASKS_RULE.claims("It's raining in Buenos Aires.")


def test_claims_complete_and_task_inventory():
    assert TASKS_RULE.claims(
        "Done — I closed all those pending tasks."
    )
    assert TASKS_RULE.claims(
        "I've completed the open tasks."
    )
    assert TASKS_RULE.claims(
        "You have 5 open tasks: Go for a run."
    )
    assert TASKS_RULE.claims(
        "You don't have any pending tasks."
    )
    assert TASKS_RULE.claims("Cerré todas las tareas.")


def test_prose_tool_embedded_in_spoken_reply_retries():
    """Model pastes tasks_create_with_reminder(...) into TTS text."""
    tools = set(TASKS_RULE.tools)
    grounding = default_grounding(tools)
    answer = (
        "I'll remind you to go running in two hours.\n\n"
        "tasks_create_with_reminder(\n"
        '  title="Go to run",\n'
        '  message="Es hora de salir a correr",\n'
        "  due_in_minutes=120\n"
        ")"
    )
    first = grounding.review(answer, tools_used=set())
    assert first.retry
    assert "tasks_create_with_reminder" in (first.log or "")
    assert first.nudge


def test_ungrounded_remind_claim_retries():
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "I'll remind you in one minute to go to the bathroom.",
        tools_used=set(),
    )
    assert first.retry
    assert "tasks_create_with_reminder" in (first.nudge or "")


def test_ungrounded_set_reminder_claim_retries():
    """Natalia-style: promise without tool must retry."""
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "I'll set a reminder for you to talk to Natalia tomorrow morning.\n"
        "I'll create a reminder for you to talk to Natalia at 9am tomorrow.\n"
        "Would you like me to also create a task for this conversation, "
        "or would you prefer just the reminder?",
        tools_used=set(),
    )
    assert first.retry
    assert "reminders_create" in (first.nudge or "")


def test_ungrounded_remind_falls_back():
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "I'll remind you soon.",
        tools_used=set(),
    )
    assert first.retry
    second = grounding.review(
        "I'll remind you soon.",
        tools_used=set(),
    )
    assert not second.retry
    assert "task/reminder store" in second.answer


def test_real_tool_allows_confirmation():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_create_with_reminder",
        {
            "ok": True,
            "task": {"title": "Go for a run"},
            "job": {"fire_at": "2026-09-25T17:57:00-03:00"},
        },
    )
    verdict = grounding.review(
        "Sure.",
        tools_used={"tasks_create_with_reminder"},
    )
    assert "Go for a run" in verdict.answer
    assert "17:57" in verdict.answer


def test_ungrounded_list_claim_retries():
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "Here are your pending reminders:\n\n- Stretch after study",
        tools_used=set(),
    )
    assert first.retry
    assert "reminders_list" in (first.nudge or "")


def test_list_confirmation_from_tool():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "reminders_list",
        {
            "ok": True,
            "count": 2,
            "jobs": [
                {
                    "payload": {"message": "Stretch before studying"},
                    "fire_at": "2026-09-25T16:33:44-03:00",
                },
                {
                    "payload": {"message": "Stretch after study session"},
                    "fire_at": "2026-09-25T16:34:37-03:00",
                },
            ],
        },
    )
    verdict = grounding.review(
        "Sure.",
        tools_used={"reminders_list"},
    )
    assert "2 pending" in verdict.answer
    assert "Stretch before studying" in verdict.answer
    assert "Stretch after study session" in verdict.answer
    assert "16:33" in verdict.answer
    assert "16:34" in verdict.answer
    # Must not keep model-invented relative times if present in draft.
    assert "fires in 2 minutes" not in verdict.answer


def test_tasks_list_confirmation_from_tool():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_list",
        {
            "ok": True,
            "count": 2,
            "tasks": [
                {"title": "Go for a run", "status": "open"},
                {"title": "Send message to Adi", "status": "open"},
            ],
        },
    )
    verdict = grounding.review("Sure.", tools_used={"tasks_list"})
    assert "2 open tasks" in verdict.answer
    assert "Go for a run" in verdict.answer
    assert "Send message to Adi" in verdict.answer


def test_tasks_complete_confirmation_from_tool():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_complete",
        {"ok": True, "task": {"title": "Go for a run", "status": "done"}},
    )
    verdict = grounding.review("Ok.", tools_used={"tasks_complete"})
    assert 'marked "Go for a run" complete' in verdict.answer


def test_ungrounded_complete_claim_retries():
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "I've closed all those pending tasks.",
        tools_used=set(),
    )
    assert first.retry
    assert "tasks_complete" in (first.nudge or "")
