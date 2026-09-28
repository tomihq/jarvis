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
    proposed = task_tools.tasks_propose_deadline(
        title="Salir a correr",
        message="Es hora de salir a correr",
        due_type="absolute",
        local_datetime="2026-09-28T19:00:00",
    )
    assert proposed["ok"] is True
    created = task_tools.tasks_confirm_pending()
    assert created["ok"] is True
    assert created["task"]["id"]
    assert created["job"]["task_id"] == created["task"]["id"]
    assert created["job"]["fire_at"].endswith("Z")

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
    proposed = reminder_tools.reminders_propose(
        message="Just a nudge",
        due_type="absolute",
        local_datetime="2026-09-28T19:00:00",
    )
    assert proposed["ok"] is True
    result = task_tools.tasks_confirm_pending()
    assert result["ok"] is True
    assert result["job"]["task_id"] is None
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert listed["jobs"][0]["title"] == "Just a nudge"


def test_reminders_list_uses_task_title(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    proposed = task_tools.tasks_propose_deadline(
        title="Call Emilia",
        due_type="absolute",
        local_datetime="2026-09-28T09:00:00",
        message="Please call Emilia tomorrow at 9am",
    )
    assert proposed["ok"] is True
    created = task_tools.tasks_confirm_pending()
    assert created["ok"] is True
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    job = listed["jobs"][0]
    assert job["title"] == "Call Emilia"
    assert "Please call Emilia" in job["payload"]["message"]


def test_reminders_cancel_all(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    reminder_tools.reminders_propose(
        message="One",
        due_type="absolute",
        local_datetime="2026-09-28T10:00:00",
    )
    task_tools.tasks_confirm_pending()
    reminder_tools.reminders_propose(
        message="Two",
        due_type="absolute",
        local_datetime="2026-09-28T11:00:00",
    )
    task_tools.tasks_confirm_pending()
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
    reminder_tools.reminders_propose(
        message="Time to stretch",
        due_type="absolute",
        local_datetime="2026-09-28T10:00:00",
    )
    task_tools.tasks_confirm_pending()
    reminder_tools.reminders_propose(
        message="Time to study",
        due_type="absolute",
        local_datetime="2026-09-28T11:00:00",
    )
    task_tools.tasks_confirm_pending()
    result = reminder_tools.reminders_cancel(message_contains="stretch")
    assert result["ok"] is True
    assert result["count"] == 1
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert "study" in listed["jobs"][0]["payload"]["message"].lower()
