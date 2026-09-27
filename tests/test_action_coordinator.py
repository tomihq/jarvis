"""Exclusive confirmation resource: serialize Natalia then Emilia."""

from state.action_coordinator import USER_CONFIRMATION, ActionCoordinator
from state.jarvis_state import JarvisState
from tools import task_tools
from agents.tool_grounding import TASKS_RULE, ToolGrounding


def test_second_propose_queues_does_not_overwrite(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    first = task_tools.tasks_propose_deadline(
        title="Call Natalia",
        message="Reminder to call Natalia",
        local_datetime="2026-09-28T09:00:00",
    )
    assert first["ok"] is True
    assert first["queued"] is False
    assert first["proposed"] is True
    assert "Natalia" in first["ask"]

    second = task_tools.tasks_propose_deadline(
        title="Call Emilia",
        message="Reminder to call Emilia",
        local_datetime="2026-09-30T21:00:00",
    )
    assert second["ok"] is True
    assert second["queued"] is True
    assert second["ask"] is None
    assert second["queue_position"] == 1

    active = state.session.pending_confirmation
    assert active is not None
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T12:00:00Z"
    assert state.session.actions.queued_count() == 1


def test_confirm_natalia_then_promotes_emilia(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call Natalia",
        local_datetime="2026-09-28T09:00:00",
    )
    task_tools.tasks_propose_deadline(
        title="Call Emilia",
        local_datetime="2026-09-30T21:00:00",
    )
    natalia_utc = state.session.pending_confirmation["due_utc"]

    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["task"]["title"] == "Call Natalia"
    assert confirmed["job"]["fire_at"] == natalia_utc
    assert confirmed.get("next_pending") is not None
    assert confirmed["next_pending"]["title"] == "Call Emilia"
    assert "Emilia" in confirmed["next_ask"]

    # Emilia is now the active confirmation — not yet created.
    active = state.session.pending_confirmation
    assert active is not None
    assert active["title"] == "Call Emilia"
    assert len(state.delayed_jobs.list_pending()) == 1

    confirmed2 = task_tools.tasks_confirm_pending()
    assert confirmed2["ok"] is True
    assert confirmed2["task"]["title"] == "Call Emilia"
    assert confirmed2.get("next_pending") is None
    assert state.session.pending_confirmation is None
    assert len(state.delayed_jobs.list_pending()) == 2


def test_revise_stays_on_active_does_not_promote(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call Natalia",
        local_datetime="2026-09-28T09:00:00",
    )
    task_tools.tasks_propose_deadline(
        title="Call Emilia",
        local_datetime="2026-09-30T21:00:00",
    )
    revised = task_tools.tasks_revise_pending(
        local_datetime="2026-09-28T10:00:00",
    )
    assert revised["ok"] is True
    assert "10:00" in revised["local_label"]
    active = state.session.pending_confirmation
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T13:00:00Z"
    assert state.session.actions.queued_count() == 1
    assert state.delayed_jobs.list_pending() == []


def test_grounding_keeps_first_ask_when_second_queued():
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
            "ok": True,
            "queued": True,
            "ask": None,
            "queue_position": 1,
        },
    )
    verdict = grounding.review("Sure.", tools_used={"tasks_propose_deadline"})
    assert "Natalia" in verdict.answer
    assert "Emilia" not in verdict.answer


def test_grounding_confirm_then_next_ask():
    grounding = ToolGrounding([TASKS_RULE], set(TASKS_RULE.tools))
    grounding.observe(
        "tasks_confirm_pending",
        {
            "ok": True,
            "confirmed": True,
            "local_label": "September 28, 2026 at 09:00",
            "task": {"title": "Call Natalia"},
            "job": {"fire_at": "2026-09-28T12:00:00Z"},
            "next_pending": {"title": "Call Emilia"},
            "next_ask": (
                'I\'ll create the reminder for "Call Emilia" on '
                "September 30, 2026 at 21:00 your local time. "
                "Is that correct?"
            ),
        },
    )
    verdict = grounding.review("Done.", tools_used={"tasks_confirm_pending"})
    assert "Call Natalia" in verdict.answer
    assert "Call Emilia" in verdict.answer
    assert "Is that correct" in verdict.answer


def test_propose_same_title_revises_active_not_queue(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call Natalia",
        local_datetime="2026-09-28T09:00:00",
    )
    task_tools.tasks_propose_deadline(
        title="Call Emilia",
        local_datetime="2026-09-30T21:00:00",
    )
    # Correction that wrongly uses propose — must revise active Natalia.
    revised = task_tools.tasks_propose_deadline(
        title="Call Natalia",
        local_datetime="2026-09-28T10:00:00",
    )
    assert revised.get("revised") is True or revised.get("propose_rerouted")
    assert revised["queued"] is False
    active = state.session.pending_confirmation
    assert active["title"] == "Call Natalia"
    assert active["due_utc"] == "2026-09-28T13:00:00Z"
    assert state.session.actions.queued_count() == 1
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
