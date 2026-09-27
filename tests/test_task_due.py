"""Tests for relative/absolute due resolution (host clock, not LLM math)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from state.jarvis_state import JarvisState
from tools import task_tools
from tools.task_tools import resolve_due


TZ = ZoneInfo("America/Argentina/Buenos_Aires")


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


def test_tasks_create_due_in_minutes(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    before = datetime.now().astimezone()
    result = task_tools.tasks_create(
        "Watch Iron Man 3",
        due_in_minutes=60,
    )
    assert result["ok"] is True
    due = datetime.fromisoformat(result["task"]["due"])
    delta = (due - before).total_seconds()
    assert 59 * 60 <= delta <= 61 * 60
    # Deadline ⇒ automatic reminder (same fire_at as due).
    assert result.get("job") is not None
    assert result["job"]["task_id"] == result["task"]["id"]
    assert result["job"]["fire_at"] == result["task"]["due"]
    pending = state.delayed_jobs.list_pending()
    assert len(pending) == 1
    assert pending[0].task_id == result["task"]["id"]


def test_tasks_create_without_due_has_no_reminder(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = task_tools.tasks_create("Study Algebra")
    assert result["ok"] is True
    assert result["task"]["due"] is None
    assert "job" not in result
    assert state.delayed_jobs.list_pending() == []


def test_current_time_returns_iso():
    out = task_tools.current_time()
    assert "iso" in out
    assert "timezone" in out
    datetime.fromisoformat(out["iso"])
