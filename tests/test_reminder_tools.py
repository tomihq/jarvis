"""Use-case and tool tests for Task + DelayedJob pairing."""

from state.delayed_job_store import DelayedJobStore
from state.jarvis_state import JarvisState
from state.task_reminder_use_cases import (
    complete_task_and_cancel_reminder,
    create_task_with_reminder,
)
from state.task_store import TaskStore
from tools import reminder_tools, task_tools


def test_create_task_with_reminder_atomic(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Salir a correr",
        message="Es hora de salir a correr",
        fire_at="2026-09-25T19:00:00-03:00",
    )
    assert task.status == "open"
    assert job.task_id == task.id
    assert job.status == "pending"
    assert job.payload["message"] == "Es hora de salir a correr"


def test_create_compensates_when_job_fails(tmp_path, monkeypatch):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")

    def boom(**kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(jobs, "create", boom)
    try:
        create_task_with_reminder(
            tasks,
            jobs,
            title="X",
            message="X",
            fire_at="2026-09-25T19:00:00-03:00",
        )
        assert False, "expected raise"
    except RuntimeError:
        pass
    # Compensation cancelled the task (status cancelled, not open).
    open_tasks = tasks.list(status="open")
    assert open_tasks == []


def test_complete_cancels_reminder(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task, job = create_task_with_reminder(
        tasks,
        jobs,
        title="Álgebra",
        message="Estudiar",
        fire_at="2026-09-25T20:00:00-03:00",
    )
    done, cancelled = complete_task_and_cancel_reminder(
        tasks, jobs, task.id
    )
    assert done is not None
    assert done.status == "done"
    assert len(cancelled) == 1
    assert jobs.get(job.id).status == "cancelled"


def test_tools_create_with_reminder_and_complete(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    created = reminder_tools.tasks_create_with_reminder(
        title="Salir a correr",
        message="Es hora de salir a correr",
        due_at_local="19:00",
    )
    assert created["ok"] is True
    assert created["task"]["id"]
    assert created["job"]["task_id"] == created["task"]["id"]

    done = task_tools.tasks_complete(task_id=created["task"]["id"])
    assert done["ok"] is True
    assert done["task"]["status"] == "done"
    assert any(
        j["status"] == "cancelled"
        for j in done.get("cancelled_jobs", [])
    ) or state.delayed_jobs.get(created["job"]["id"]).status == (
        "cancelled"
    )


def test_reminders_create_standalone(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = reminder_tools.reminders_create(
        message="Just a nudge",
        due_in_minutes=60,
    )
    assert result["ok"] is True
    assert result["job"]["task_id"] is None
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1


def test_reminders_cancel_all(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    reminder_tools.reminders_create(
        message="One",
        due_in_minutes=10,
    )
    reminder_tools.reminders_create(
        message="Two",
        due_in_minutes=20,
    )
    assert reminder_tools.reminders_list()["count"] == 2
    cancelled = reminder_tools.reminders_cancel(all_pending=True)
    assert cancelled["ok"] is True
    assert cancelled["count"] == 2
    assert reminder_tools.reminders_list()["count"] == 0


def test_reminders_cancel_by_message(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    reminder_tools.reminders_create(
        message="Time to stretch",
        due_in_minutes=10,
    )
    reminder_tools.reminders_create(
        message="Time to study",
        due_in_minutes=20,
    )
    result = reminder_tools.reminders_cancel(message_contains="stretch")
    assert result["ok"] is True
    assert result["count"] == 1
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert "study" in listed["jobs"][0]["payload"]["message"].lower()
