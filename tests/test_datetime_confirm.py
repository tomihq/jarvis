"""Tests for deterministic local→UTC conversion and propose/confirm."""

import inspect
from datetime import datetime
from zoneinfo import ZoneInfo

from config import DEFAULT_TIMEZONE
from state.jarvis_state import JarvisState
from tools import reminder_tools, task_tools
from tools.datetime_convert import (
    format_stored_as_local,
    get_current_datetime_payload,
    local_naive_to_utc_iso,
)


TZ = ZoneInfo(DEFAULT_TIMEZONE)


def test_default_timezone_is_buenos_aires():
    assert DEFAULT_TIMEZONE == "America/Argentina/Buenos_Aires"


def test_get_current_datetime_payload_shape():
    now = datetime(2026, 9, 27, 19, 44, 0, tzinfo=TZ)
    out = get_current_datetime_payload(DEFAULT_TIMEZONE, now=now)
    assert out["timezone"] == DEFAULT_TIMEZONE
    assert out["utc"] == "2026-09-27T22:44:00Z"
    assert out["local"].startswith("2026-09-27T19:44:00")
    assert "-03:00" in out["local"]


def test_get_current_datetime_tool_uses_bound_timezone(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.set_timezone(DEFAULT_TIMEZONE)
    out = task_tools.get_current_datetime()
    assert out["timezone"] == DEFAULT_TIMEZONE
    assert out["utc"].endswith("Z")
    assert "T" in out["local"]


def test_local_to_utc_round_trip():
    due_utc, label, err = local_naive_to_utc_iso(
        "2026-09-28T09:00:00",
        DEFAULT_TIMEZONE,
    )
    assert err is None
    assert due_utc == "2026-09-28T12:00:00Z"
    assert label == "September 28, 2026 at 09:00"
    assert format_stored_as_local(due_utc, DEFAULT_TIMEZONE) == label


def test_reject_utc_or_offset_from_model():
    _, _, err = local_naive_to_utc_iso(
        "2026-09-28T12:00:00Z",
        DEFAULT_TIMEZONE,
    )
    assert err is not None
    _, _, err2 = local_naive_to_utc_iso(
        "2026-09-28T09:00:00-03:00",
        DEFAULT_TIMEZONE,
    )
    assert err2 is not None


def test_propose_sets_pending_without_creating(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = task_tools.tasks_propose_deadline(
        title="Call John",
        message="Time to call John",
        due_type="absolute",
        local_datetime="2026-09-28T09:00:00",
    )
    assert result["ok"] is True
    assert result["proposed"] is True
    assert result["pending"]["due_utc"] == "2026-09-28T12:00:00Z"
    assert state.session.pending_confirmation is not None
    assert state.tasks.list(status="open") == []
    assert state.delayed_jobs.list_pending() == []


def test_confirm_uses_frozen_due_utc(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call John",
        message="Time to call John",
        due_type="absolute",
        local_datetime="2026-09-28T09:00:00",
    )
    frozen = state.session.pending_confirmation["due_utc"]
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["confirmed"] is True
    assert confirmed["job"]["fire_at"] == frozen
    assert confirmed["task"]["due"] == frozen
    assert state.session.pending_confirmation is None
    assert len(state.delayed_jobs.list_pending()) == 1


def test_confirm_pending_has_no_temporal_params():
    sig = inspect.signature(task_tools.tasks_confirm_pending)
    # May accept **kwargs to ignore model junk; no required params.
    for param in sig.parameters.values():
        assert param.default is not inspect.Parameter.empty or (
            param.kind == inspect.Parameter.VAR_KEYWORD
        )


def test_confirm_ignores_model_kwargs(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call John",
        message="Time to call John",
        due_type="absolute",
        local_datetime="2026-09-28T09:00:00",
    )
    frozen = state.session.pending_confirmation["due_utc"]
    # Model sometimes invents status=success — must still confirm.
    confirmed = task_tools.tasks_confirm_pending(status="success")
    assert confirmed["ok"] is True
    assert confirmed["job"]["fire_at"] == frozen
    assert state.session.pending_confirmation is None


def test_revise_pending_replaces_due_utc(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    task_tools.tasks_propose_deadline(
        title="Call John",
        due_type="absolute",
        local_datetime="2026-09-28T09:00:00",
    )
    revised = task_tools.tasks_revise_pending(
        due_type="absolute",
        local_datetime="2026-09-28T10:00:00",
    )
    assert revised["ok"] is True
    assert revised["pending"]["due_utc"] == "2026-09-28T13:00:00Z"
    assert "10:00" in revised["local_label"]
    assert state.tasks.list(status="open") == []


def test_direct_create_tools_are_gated(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    blocked = reminder_tools.tasks_create_with_reminder(
        title="X",
        due_at_local="19:00",
    )
    assert blocked["ok"] is False
    assert "propose" in blocked["error"].lower()
    blocked2 = reminder_tools.reminders_create(
        message="nudge",
        due_in_minutes=10,
    )
    assert blocked2["ok"] is False


def test_tasks_create_rejects_due_args(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = task_tools.tasks_create("X", due_in_minutes=30)
    assert result["ok"] is False


def test_legacy_resolve_due_clock_only():
    from tools.task_tools import resolve_due

    now = datetime(2026, 9, 25, 14, 30, 0, tzinfo=TZ)
    due, err = resolve_due(due_at_local="19:00", now=now)
    assert err is None
    assert due == datetime(2026, 9, 25, 19, 0, 0, tzinfo=TZ).isoformat()
    # No tomorrow NL prefix support.
    due2, err2 = resolve_due(due_at_local="tomorrow 09:00", now=now)
    assert due2 is None
    assert err2 is not None
