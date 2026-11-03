"""Grounding for task / reminder claims and embedded prose tool calls."""

from agents.tool_grounding import (
    INTERNAL_TOOL_FALLBACK,
    TASKS_RULE,
    ToolGrounding,
    default_grounding,
    tasks_propose_confirmation,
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
    """Model pastes tasks_propose_deadline(...) into TTS text."""
    tools = set(TASKS_RULE.tools)
    grounding = default_grounding(tools)
    answer = (
        "I'll remind you to go running in two hours.\n\n"
        "tasks_propose_deadline(\n"
        '  title="Go to run",\n'
        '  message="Es hora de salir a correr",\n'
        '  local_datetime="2026-09-28T09:00:00"\n'
        ")"
    )
    first = grounding.review(answer, tools_used=set())
    assert first.retry
    assert "tasks_propose_deadline" in (first.log or "")
    assert first.nudge


def test_ungrounded_remind_claim_retries():
    grounding = default_grounding(set(TASKS_RULE.tools))
    first = grounding.review(
        "I'll remind you in one minute to go to the bathroom.",
        tools_used=set(),
    )
    assert first.retry
    assert "tasks_propose_deadline" in (first.nudge or "")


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
    assert "reminders_propose" in (first.nudge or "")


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


def test_propose_confirmation_grounds_proposal_speech():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": True,
            "proposed": True,
            "local_label": "September 28, 2026 at 09:00",
            "ask": (
                'I\'ll create the reminder for "Call John" on '
                "September 28, 2026 at 09:00 your local time. "
                "Is that correct?"
            ),
        },
    )
    verdict = grounding.review(
        "Sure.",
        tools_used={"tasks_propose_deadline"},
    )
    assert "Call John" in verdict.answer
    assert "09:00" in verdict.answer
    assert "Is that correct" in verdict.answer


def test_confirm_pending_grounds_done():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="yes",
        source_user_text=(
            "Remind me to call John tomorrow at 9, "
            "then remind me to call Emilia on September 30"
        ),
    )
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": True,
            "confirmed": True,
            "local_label": "September 28, 2026 at 09:00",
            "task": {"title": "Call John"},
            "job": {"fire_at": "2026-09-28T12:00:00Z"},
        },
    )
    first = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending"},
    )
    assert first.retry is True
    verdict = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending"},
    )
    assert "Call John" in verdict.answer
    assert "09:00" in verdict.answer
    assert verdict.answer.startswith("Done")


_CONFIRM_OK = {
    "ok": True,
    "confirmed": True,
    "local_label": "October 15, 2026 at 21:00",
    "job": {
        "fire_at": "2026-10-16T00:00:00Z",
        "payload": {"message": "See Resident Evil with Thomy"},
    },
}


def test_bare_yes_settles_turn_after_confirm():
    """Live bug: 'Yes' → confirm ok → model got another round and called
    tasks_propose_deadline(task_id=None) → user heard a Python error
    instead of the Done. The host must close the turn after the confirm."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="Yes",
        active_ask="I'll remind you on October 15, 2026 at 21:00. Correct?",
        source_user_text=(
            'Could you add: "See Resident Evil with Thomy" at tomorrow night?'
        ),
    )
    assert grounding.settled_answer(set()) is None
    grounding.observe("tasks_confirm_pending", _CONFIRM_OK)
    settled = grounding.settled_answer({"tasks_confirm_pending"})
    assert settled is not None
    assert settled.startswith("Done")
    assert "See Resident Evil with Thomy" in settled
    assert "21:00" in settled


def test_bare_no_settles_turn_after_discard():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True, user_text="No, thanks.", source_user_text="remind me X"
    )
    grounding.observe("tasks_discard_pending", {"ok": True})
    settled = grounding.settled_answer({"tasks_discard_pending"})
    assert settled == "Okay, cancelled that proposal."


def test_yes_with_new_intent_does_not_settle():
    """'Yes, and also …' still has work for the model after the confirm."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="Yes, and also remind me to buy milk at 5",
        source_user_text="remind me to call John at 9",
    )
    grounding.observe("tasks_confirm_pending", _CONFIRM_OK)
    assert grounding.settled_answer({"tasks_confirm_pending"}) is None


def test_multi_item_source_does_not_settle():
    """Multi-item request: the next item must still be proposed."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="yes",
        source_user_text=(
            "Remind me to call John tomorrow at 9, "
            "then remind me to call Emilia on September 30"
        ),
    )
    grounding.observe("tasks_confirm_pending", _CONFIRM_OK)
    assert grounding.settled_answer({"tasks_confirm_pending"}) is None


def test_failed_propose_after_confirm_keeps_done():
    """A side effect already happened; a later bad propose must not mask it."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(pending=True, user_text="yes")
    grounding.observe("tasks_confirm_pending", _CONFIRM_OK)
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": False,
            "error": (
                "tasks_propose_deadline() got an unexpected keyword "
                "argument 'task_id'"
            ),
        },
    )
    verdict = grounding.review(
        "There is no task id provided.",
        tools_used={"tasks_confirm_pending", "tasks_propose_deadline"},
    )
    assert verdict.answer.startswith("Done")
    assert "See Resident Evil with Thomy" in verdict.answer
    assert "unexpected keyword" not in verdict.answer


def test_relative_due_for_stated_clock_retries_then_falls_back():
    """'9pm' → relative 1 day rejected by host → nudge absolute resend."""
    from agents.tool_grounding import CLOCK_SHAPE_FALLBACK

    rejected = {
        "ok": False,
        "code": "clock_given_use_absolute",
        "error": "the user stated a clock time — a relative offset …",
    }
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(pending=False, user_text="9pm")
    grounding.observe("reminders_propose", rejected)
    first = grounding.review(
        "I'll remind you tomorrow.", tools_used={"reminders_propose"}
    )
    assert first.retry is True
    assert "absolute" in (first.nudge or "")

    # Model resends correctly → normal proposal ask wins.
    grounding.observe(
        "reminders_propose",
        {
            "ok": True,
            "proposed": True,
            "ask": "I'll remind you on October 15, 2026 at 21:00. Correct?",
        },
    )
    verdict = grounding.review("Ok?", tools_used={"reminders_propose"})
    assert verdict.retry is False
    assert "21:00" in verdict.answer

    # Model ignores the nudge → user hears a plain sentence, no contract text.
    grounding2 = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding2.set_pending_context(pending=False, user_text="9pm")
    grounding2.observe("reminders_propose", rejected)
    assert grounding2.review("x", tools_used={"reminders_propose"}).retry
    final = grounding2.review("x", tools_used={"reminders_propose"})
    assert final.answer == CLOCK_SHAPE_FALLBACK
    assert "relative" not in final.answer


def test_tool_call_confirm_failure_is_not_a_reminder():
    """Live bug: confirming execute(brave) was spoken as a reminder."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": False,
            "kind": "tool_call",
            "error": "Executable not found on PATH: brave",
            "args": {
                "tool": "execute",
                "arguments": {"command": "brave"},
            },
        },
    )
    verdict = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending"},
    )
    assert "reminder" not in verdict.answer.lower()
    assert "isn't available" in verdict.answer
    assert "PATH" not in verdict.answer


def test_confirm_failure_no_done():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_confirm_pending",
        {"ok": False, "error": "disk full"},
    )
    verdict = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending"},
    )
    assert "Couldn't" in verdict.answer
    assert not verdict.answer.startswith("Done —")


def test_confirm_exception_shaped_error_no_done():
    """Agent exception results used to lack ok=False — must not say Done."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": False,
            "error": (
                "tasks_confirm_pending() got an unexpected "
                "keyword argument 'status'"
            ),
        },
    )
    verdict = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending"},
    )
    assert "Couldn't" in verdict.answer
    assert "Done —" not in verdict.answer


def test_affirmative_with_pending_forces_confirm():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(pending=True, user_text="yes")
    first = grounding.review("Ok.", tools_used=set())
    assert first.retry
    assert "tasks_confirm_pending" in (first.nudge or "")


def test_bare_no_forces_discard_not_respeaking_ask():
    """Live bug: 'No.' → model propose-failed → host re-spoke Buy gifts ask."""
    ask = (
        'I\'ll create the reminder for "Buy gifts" on '
        "October 14, 2026 at 03:29 your local time. Is that correct?"
    )
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="No.",
        active_ask=ask,
    )
    grounding.observe(
        "reminders_propose",
        {
            "ok": False,
            "error": "Another confirmation is already active.",
            "active_ask": ask,
        },
    )
    first = grounding.review(
        "You have an active confirmation…",
        tools_used={"reminders_propose"},
    )
    assert first.retry
    assert "tasks_discard_pending" in (first.nudge or "")
    assert ask not in first.answer or first.retry


def test_no_i_didnt_ask_forces_discard():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="No. I didn't ask for that.",
        active_ask='I\'ll create the reminder for "Buy gifts"…',
    )
    first = grounding.review("Sure.", tools_used=set())
    assert first.retry
    assert "tasks_discard_pending" in (first.nudge or "")


def test_affirmative_yes_jarvis_thats_correct():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="Yes Jarvis, that's correct.",
    )
    first = grounding.review("Sure.", tools_used=set())
    assert first.retry
    assert "tasks_confirm_pending" in (first.nudge or "")


def test_unexpected_keyword_is_not_spoken():
    """Live failure: TypeError text reached TTS via propose confirmer."""
    spoken = tasks_propose_confirmation(
        {
            "ok": False,
            "error": (
                "tasks_create() got an unexpected keyword "
                "argument 'due_type'"
            ),
        }
    )
    assert spoken == INTERNAL_TOOL_FALLBACK
    assert "unexpected keyword" not in (spoken or "")
    assert "due_type" not in (spoken or "")


def test_json_prose_ask_specialist_retries():
    """Live failure: model pasted Ollama JSON tool call into speech."""
    tools = set(TASKS_RULE.tools) | {"ask_specialist"}
    grounding = default_grounding(tools)
    answer = (
        "I'll try to assist you with a specialist tool. Here's a JSON "
        'object with the necessary parameters: {"name": "ask_specialist", '
        '"parameters": {"role": "research", '
        '"brief": "help with linear algebra problems"}}'
    )
    first = grounding.review(answer, tools_used=set())
    assert first.retry
    assert "ask_specialist" in (first.nudge or "")
    second = grounding.review(answer, tools_used=set())
    assert not second.retry
    assert "didn't actually run" in second.answer.lower()


def test_openai_style_json_prose_tool_call_retries():
    """Live failure: model pasted {"type":"function","name":…} into speech.

    Detector only matched Ollama {"name":…,"parameters":…}, so the JSON
    reached the chat UI for utterances like "make restart".
    """
    grounding = default_grounding(set(TASKS_RULE.tools))
    answer = (
        "Let's start fresh.\n"
        "To confirm, you want to make a restart in the context of your "
        "project or task, correct?\n"
        '{"type":"function","name":"tasks_revise_pending",'
        '"parameters":{"brief":"Restart the project"}}'
    )
    first = grounding.review(answer, tools_used=set())
    assert first.retry
    assert "tasks_revise_pending" in (first.nudge or "")
    assert '{"type"' not in first.nudge
    second = grounding.review(answer, tools_used=set())
    assert not second.retry
    # Domain rule fallback (not the generic prose string).
    assert "task/reminder store" in second.answer.lower()
    assert "tasks_revise_pending" not in second.answer
    assert '{"type"' not in second.answer


def test_linear_algebra_ask_specialist_json_never_spoken():
    """Screenshot failure: study-help turn pasted ask_specialist JSON."""
    tools = set(TASKS_RULE.tools) | {"ask_specialist"}
    grounding = default_grounding(tools)
    answer = (
        "I'll see if I can find a specialist to help with Linear Algebra."
        '{"type":"function","name":"ask_specialist","parameters":'
        '{"role":"research","brief":"Help with Linear Algebra"}}'
    )
    first = grounding.review(answer, tools_used=set())
    assert first.retry
    assert "ask_specialist" in (first.nudge or "")
    second = grounding.review(answer, tools_used=set())
    assert not second.retry
    assert "didn't actually run" in second.answer.lower()
    assert "ask_specialist" not in second.answer
    assert '{"type"' not in second.answer
    assert "Linear Algebra" not in second.answer or "didn't" in second.answer.lower()
    assert '"type"' not in second.answer


def test_correction_forces_revise_not_propose():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="No, that's not correct. Natalia tomorrow at 9am.",
        active_ask='I\'ll create the reminder for "Call Natalia"…',
    )
    first = grounding.review(
        "Now, for Call Emilia…",
        tools_used=set(),
    )
    assert first.retry
    assert "tasks_revise_pending" in (first.nudge or "")
    assert "propose" in (first.nudge or "").lower()


def test_relative_time_soft_correction_forces_revise():
    """Live failure: pending ask at 02:00, user says 'in 30 minutes'.

    Without soft-correction detection the host re-spoke the stale ask.
    """
    stale = (
        'I\'ll create the reminder for "Change Sound Request domain" '
        "on October 8, 2026 at 02:00 your local time. Is that correct?"
    )
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="Now, maybe remind me in 30 minutes from now.",
        active_ask=stale,
    )
    first = grounding.review(stale, tools_used=set())
    assert first.retry
    assert "tasks_revise_pending" in (first.nudge or "")
    assert "relative" in (first.nudge or "").lower()

    # After a forced retry still without revise: do NOT re-speak 02:00.
    second = grounding.review(stale, tools_used=set())
    assert not second.retry
    assert "02:00" not in second.answer
    assert "couldn't update" in second.answer.lower()


def test_unresolved_active_respeaking_ask():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=True,
        user_text="hmm",
        active_ask='I\'ll create the reminder for "Call Natalia" on September 28, 2026 at 09:00. Is that correct?',
    )
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": False,
            "error": "Another confirmation is already active.",
            "active_ask": (
                'I\'ll create the reminder for "Call Natalia" on '
                "September 28, 2026 at 09:00. Is that correct?"
            ),
        },
    )
    verdict = grounding.review(
        'Now, for "Call Emilia" on September 30 at 21:00. Is that correct?',
        tools_used={"tasks_propose_deadline"},
    )
    assert "Natalia" in verdict.answer
    assert "Emilia" not in verdict.answer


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
                    "title": "Call Emilia",
                    "payload": {
                        "message": "Please call Emilia tomorrow at 9am"
                    },
                    "fire_at": "2026-09-28T12:00:00Z",
                },
                {
                    "title": "Call Natalia",
                    "payload": {
                        "message": "Please call Natalia on September 30"
                    },
                    "fire_at": "2026-10-01T00:00:00Z",
                },
            ],
        },
    )
    verdict = grounding.review(
        "Sure.",
        tools_used={"reminders_list"},
    )
    assert verdict.answer.startswith("Your pending reminders are:")
    assert '"Call Emilia"' in verdict.answer
    assert '"Call Natalia"' in verdict.answer
    # Prefer title over long spoken payload message.
    assert "Please call Emilia" not in verdict.answer
    assert "September 28, 2026 at 09:00" in verdict.answer
    assert "September 30, 2026 at 21:00" in verdict.answer
    assert "(in " not in verdict.answer
    assert "fires in 2 minutes" not in verdict.answer


def test_list_confirmation_falls_back_to_message():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "reminders_list",
        {
            "ok": True,
            "count": 1,
            "jobs": [
                {
                    "payload": {"message": "Stretch before studying"},
                    "fire_at": "2026-09-25T16:33:44-03:00",
                },
            ],
        },
    )
    verdict = grounding.review(
        "Sure.",
        tools_used={"reminders_list"},
    )
    assert '"Stretch before studying"' in verdict.answer
    assert "September 25, 2026 at 16:33" in verdict.answer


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
