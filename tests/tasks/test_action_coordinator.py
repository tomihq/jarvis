"""Exclusive confirmation: one active propose; sequential isolation."""

from state.jarvis_state import JarvisState
from tools import task_tools
from agents.tool_grounding import TASKS_RULE, ToolGrounding


def _propose(title: str, local_datetime: str, message: str | None = None):
    return task_tools.tasks_propose_deadline(
        title=title,
        due_type="absolute",
        local_datetime=local_datetime,
        message=message or f"Reminder for {title}",
    )


def test_second_propose_while_active_is_rejected(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    first = _propose("Call Natalia", "2026-09-28T09:00:00")
    assert first["ok"] is True
    assert first["proposed"] is True
    assert "Natalia" in first["ask"]

    second = _propose("Call Emilia", "2026-09-30T21:00:00")
    assert second["ok"] is False
    assert "active" in second["error"].lower()
    assert second.get("active_ask")

    active = state.session.pending_confirmation
    assert active is not None
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T12:00:00Z"
    assert state.session.actions.queued_count() == 0


def test_confirm_then_propose_next_keeps_own_time(tmp_path):
    """Natalia T1 / Emilia T2: Emilia never inherits Natalia's time."""
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    t1 = "2026-09-28T09:00:00"
    t2 = "2026-09-30T21:00:00"
    assert _propose("Call Natalia", t1)["ok"] is True
    natalia_utc = state.session.pending_confirmation["due_utc"]
    assert natalia_utc == "2026-09-28T12:00:00Z"

    blocked = _propose("Call Emilia", t2)
    assert blocked["ok"] is False

    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["task"]["title"] == "Call Natalia"
    assert confirmed["job"]["fire_at"] == natalia_utc
    assert confirmed.get("next_pending") is None
    assert state.session.pending_confirmation is None

    second = _propose("Call Emilia", t2)
    assert second["ok"] is True
    active = state.session.pending_confirmation
    assert active["title"] == "Call Emilia"
    assert active["due_utc"] == "2026-10-01T00:00:00Z"
    assert active["due_utc"] != natalia_utc

    confirmed2 = task_tools.tasks_confirm_pending()
    assert confirmed2["ok"] is True
    assert confirmed2["task"]["title"] == "Call Emilia"
    assert confirmed2["job"]["fire_at"] == active["due_utc"]
    assert confirmed2["job"]["fire_at"] != natalia_utc
    assert len(state.delayed_jobs.list_pending()) == 2


def test_revise_stays_on_active(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    _propose("Call Natalia", "2026-09-28T09:00:00")
    revised = task_tools.tasks_revise_pending(
        due_type="absolute",
        local_datetime="2026-09-28T10:00:00",
    )
    assert revised["ok"] is True
    assert "10:00" in revised["local_label"]
    active = state.session.pending_confirmation
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T13:00:00Z"
    assert state.delayed_jobs.list_pending() == []


def test_grounding_keeps_active_ask_when_second_propose_fails():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": True,
            "queued": False,
            "proposed": True,
            "ask": 'I\'ll create the reminder for "Call Natalia"…',
        },
    )
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": False,
            "error": "Another confirmation is already active.",
            "active_ask": 'I\'ll create the reminder for "Call Natalia"…',
        },
    )
    verdict = grounding.review("Sure.", tools_used={"tasks_propose_deadline"})
    assert "Natalia" in verdict.answer
    assert "Emilia" not in verdict.answer


def test_grounding_confirm_retries_before_done():
    """After confirm-only, nudge once so multi-item requests can continue."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="yes",
        source_user_text=(
            "Remind me to call Natalia tomorrow at 9, "
            "then remind me to buy gifts on September 30"
        ),
    )
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": True,
            "confirmed": True,
            "local_label": "September 28, 2026 at 09:00",
            "task": {"title": "Call Natalia"},
            "job": {"fire_at": "2026-09-28T12:00:00Z"},
        },
    )
    first = grounding.review("Done.", tools_used={"tasks_confirm_pending"})
    assert first.retry is True
    assert "NEXT remaining" in (first.nudge or "")
    assert "checking for next remaining item" in (first.log or "")

    # Nothing left to propose — accept grounded Done.
    second = grounding.review("Done.", tools_used={"tasks_confirm_pending"})
    assert second.retry is False
    assert "Call Natalia" in second.answer
    assert "Is that correct" not in second.answer


def test_grounding_confirm_single_item_does_not_hunt_next():
    """Live bug: yes on one reminder → host forced invent 'Buy gifts'."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="Yes",
        source_user_text=(
            "I need you to remind me that I need to go to class "
            "tomorrow at 17pm"
        ),
    )
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": True,
            "confirmed": True,
            "local_label": "October 8, 2026 at 17:00",
            "task": {"title": "Go to class"},
            "job": {"fire_at": "2026-10-08T20:00:00Z"},
        },
    )
    verdict = grounding.review(
        "You'll receive a reminder tomorrow at 17:00 to go to class.",
        tools_used={"tasks_confirm_pending"},
    )
    assert verdict.retry is False
    assert "Go to class" in verdict.answer
    assert "Buy gifts" not in verdict.answer


def test_grounding_confirm_then_propose_speaks_next_ask():
    """Confirm then propose in same turn → speak the new ask, not Done."""
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": True,
            "confirmed": True,
            "local_label": "September 28, 2026 at 09:00",
            "task": {"title": "Call Natalia"},
            "job": {"fire_at": "2026-09-28T12:00:00Z"},
        },
    )
    grounding.observe(
        "tasks_propose_deadline",
        {
            "ok": True,
            "proposed": True,
            "ask": (
                'I\'ll create the reminder for "Buy gifts" on '
                "September 30, 2026 at 09:00 your local time. "
                "Is that correct?"
            ),
        },
    )
    verdict = grounding.review(
        "Done.",
        tools_used={"tasks_confirm_pending", "tasks_propose_deadline"},
    )
    assert verdict.retry is False
    assert "Buy gifts" in verdict.answer
    assert "Is that correct" in verdict.answer
    assert "Call Natalia" not in verdict.answer or "Buy gifts" in verdict.answer


def test_grounding_discard_also_retries_for_next_item():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="no",
        source_user_text=(
            "Remind me to call Natalia tomorrow at 9, "
            "then remind me to buy gifts on September 30"
        ),
    )
    grounding.observe(
        "tasks_discard_pending",
        {"ok": True, "discarded": True},
    )
    first = grounding.review("Okay.", tools_used={"tasks_discard_pending"})
    assert first.retry is True
    assert "NEXT remaining" in (first.nudge or "")
    second = grounding.review("Okay.", tools_used={"tasks_discard_pending"})
    assert second.retry is False
    assert "cancelled" in second.answer.lower()


def test_propose_same_title_revises_active(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    _propose("Call Natalia", "2026-09-28T09:00:00")
    revised = _propose("Call Natalia", "2026-09-28T10:00:00")
    assert revised.get("revised") is True or revised.get("propose_rerouted")
    active = state.session.pending_confirmation
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T13:00:00Z"
    assert state.session.actions.queued_count() == 0
    assert state.delayed_jobs.list_pending() == []


def test_reject_past_year_local_datetime():
    from tools.datetime_convert import local_naive_to_utc_iso
    from config import DEFAULT_TIMEZONE

    due, label, err = local_naive_to_utc_iso(
        "2024-09-29T09:00:00",
        DEFAULT_TIMEZONE,
    )
    assert due is None
    assert err is not None
    assert "year" in err["error"].lower()
