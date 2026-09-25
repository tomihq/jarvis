"""Pure use-case: open Tasks with overdue linked reminders."""

from datetime import datetime, timedelta, timezone

from state.delayed_job_store import DelayedJobStore
from state.task_reminder_use_cases import (
    complete_task_and_cancel_reminder,
    create_reminder_only,
    create_task_with_reminder,
    get_overdue_intentions,
)
from state.task_store import TaskStore


def _now() -> datetime:
    return datetime(2026, 9, 25, 22, 0, 0, tzinfo=timezone(timedelta(hours=-3)))


def _past() -> str:
    return "2026-09-25T19:00:00-03:00"


def _future() -> str:
    return "2026-09-25T23:00:00-03:00"


def test_open_task_with_overdue_reminder(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Salir a correr",
        message="Es hora de salir a correr",
        fire_at=_past(),
    )
    # Simulate fired reminder — Task stays open.
    jobs.mark_triggered(job.id)

    found = get_overdue_intentions(tasks, jobs, now=_now())
    assert len(found) == 1
    assert found[0].task_id == task.id
    assert found[0].task_title == "Salir a correr"
    assert found[0].reminder_id == job.id
    assert found[0].originally_due_at == _past()


def test_completed_task_excluded(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Done run",
        message="go",
        fire_at=_past(),
    )
    complete_task_and_cancel_reminder(tasks, jobs, task.id)
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_cancelled_task_excluded(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Cancelled run",
        message="go",
        fire_at=_past(),
    )
    tasks.cancel(task.id)
    jobs.cancel(job.id)
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_open_task_future_reminder_excluded(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    create_task_with_reminder(
        tasks,
        jobs,
        title="Later",
        message="later",
        fire_at=_future(),
    )
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_open_task_without_reminder_excluded(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    tasks.create("Just a task")
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_standalone_reminder_without_task_excluded(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    create_reminder_only(
        jobs,
        message="Nudge only",
        fire_at=_past(),
    )
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_cancelled_reminder_excluded_even_if_task_open(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Still open",
        message="nudge",
        fire_at=_past(),
    )
    jobs.cancel(job.id)
    assert tasks.get(task.id).status == "open"
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_pending_overdue_still_counts(tmp_path):
    """Missed / not yet marked triggered — still overdue intention."""
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Missed fire",
        message="go",
        fire_at=_past(),
    )
    assert job.status == "pending"
    found = get_overdue_intentions(tasks, jobs, now=_now())
    assert len(found) == 1
    assert found[0].reminder_id == job.id


def test_sorted_by_originally_due_at(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    create_task_with_reminder(
        tasks,
        jobs,
        title="Second",
        message="b",
        fire_at="2026-09-25T20:00:00-03:00",
    )
    create_task_with_reminder(
        tasks,
        jobs,
        title="First",
        message="a",
        fire_at="2026-09-25T18:00:00-03:00",
    )
    found = get_overdue_intentions(tasks, jobs, now=_now())
    assert [x.task_title for x in found] == ["First", "Second"]
