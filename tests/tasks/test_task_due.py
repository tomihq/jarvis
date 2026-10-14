"""Tests for relative/absolute due resolution and undated creates."""

from datetime import datetime
from zoneinfo import ZoneInfo

from config import DEFAULT_TIMEZONE
from state.jarvis_state import JarvisState
from tools import task_tools
from tools.task_tools import resolve_due


TZ = ZoneInfo(DEFAULT_TIMEZONE)


def test_due_in_minutes_adds_to_now():
    now = datetime(2026, 9, 25, 14, 0, 0, tzinfo=TZ)
    due, err = resolve_due(due_in_minutes=60, now=now)
    assert err is None
    assert due == datetime(2026, 9, 25, 15, 0, 0, tzinfo=TZ).isoformat()


def test_due_at_local_today():
    now = datetime(2026, 9, 25, 14, 30, 0, tzinfo=TZ)
    due, err = resolve_due(due_at_local="19:00", now=now)
    assert err is None
    assert due == datetime(2026, 9, 25, 19, 0, 0, tzinfo=TZ).isoformat()


def test_due_at_local_accepts_hour_only():
    now = datetime(2026, 9, 25, 10, 0, 0, tzinfo=TZ)
    due, err = resolve_due(due_at_local="19", now=now)
    assert err is None
    assert "T19:00:00" in due


def test_reject_multiple_due_inputs():
    due, err = resolve_due(due="2026-01-01T00:00:00", due_in_minutes=10)
    assert due is None
    assert err is not None
    assert err["ok"] is False


def test_tasks_create_without_due_has_no_reminder(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = task_tools.tasks_create("Study Algebra")
    assert result["ok"] is True
    assert result["proposed"] is True
    assert state.tasks.list(status="open") == []
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["task"]["due"] is None
    assert "job" not in confirmed
    assert state.delayed_jobs.list_pending() == []


def test_get_current_datetime_returns_utc_local_timezone():
    out = task_tools.get_current_datetime()
    assert "utc" in out
    assert "local" in out
    assert out["timezone"] == DEFAULT_TIMEZONE
    assert out["utc"].endswith("Z")
