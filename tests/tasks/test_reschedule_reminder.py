"""Reschedule reminder: same Task, new fire_at."""

from datetime import datetime, timedelta, timezone

from state.delayed_job_store import DelayedJobStore
from state.jarvis_state import JarvisState
from state.task_reminder_use_cases import (
    create_task_with_reminder,
    get_overdue_intentions,
    reschedule_reminder,
    reschedule_task_reminder,
)
from state.task_store import TaskStore
from tools import reminder_tools


def _now() -> datetime:
    return datetime(
        2026, 9, 25, 22, 0, 0, tzinfo=timezone(timedelta(hours=-3))
    )


def test_reschedule_keeps_task_changes_fire_at(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Salir a correr",
        message="run",
        fire_at="2026-09-25T19:00:00-03:00",
    )
    jobs.mark_triggered(job.id)
    new_fire = "2026-09-26T10:00:00-03:00"

    t2, j2, err = reschedule_task_reminder(
        tasks, jobs, task.id, new_fire, now=_now()
    )
    assert err is None
    assert t2 is not None and t2.id == task.id
    assert t2.status == "open"
    assert t2.title == "Salir a correr"
    assert j2 is not None
    assert j2.id == job.id
    assert j2.fire_at == new_fire
    assert j2.status == "pending"
    # Task due field unchanged (exact intention text/status only).
    assert tasks.get(task.id).due == "2026-09-25T19:00:00-03:00"


def test_reschedule_clears_overdue_intention(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Salir a correr",
        message="run",
        fire_at="2026-09-25T19:00:00-03:00",
    )
    jobs.mark_triggered(job.id)
    assert len(get_overdue_intentions(tasks, jobs, now=_now())) == 1

    reschedule_task_reminder(
        tasks,
        jobs,
        task.id,
        "2026-09-26T10:00:00-03:00",
        now=_now(),
    )
    assert get_overdue_intentions(tasks, jobs, now=_now()) == []


def test_reschedule_reminder_by_id(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    _task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="X",
        message="x",
        fire_at="2026-09-25T19:00:00-03:00",
    )
    updated = reschedule_reminder(
        jobs, job.id, "2026-09-26T08:00:00-03:00"
    )
    assert updated is not None
    assert updated.fire_at == "2026-09-26T08:00:00-03:00"
    assert updated.status == "pending"


def test_reschedule_rejects_cancelled(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="X",
        message="x",
        fire_at="2026-09-25T19:00:00-03:00",
    )
    jobs.cancel(job.id)
    t, j, err = reschedule_task_reminder(
        tasks, jobs, task.id, "2026-09-26T10:00:00-03:00"
    )
    assert j is None
    assert err == "No reminder linked to this task"


def test_tool_reschedule_by_title(tmp_path):
    from tools import task_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    proposed = task_tools.tasks_propose_deadline(
        title="Salir a correr",
        message="run",
        due_type="absolute",
        local_datetime="2026-09-28T19:00:00",
    )
    assert proposed["ok"] is True
    created = task_tools.tasks_confirm_pending()
    assert created["ok"] is True
    result = reminder_tools.tasks_reschedule_reminder(
        title_contains="correr",
        due_at_local="10:00",
    )
    assert result["ok"] is True
    assert result["proposed"] is True
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["ok"] is True
    assert confirmed["task"]["title"] == "Salir a correr"
    assert confirmed["job"]["status"] == "pending"
    assert "T10:00" in confirmed["job"]["fire_at"]
