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
    assert done["proposed"] is True
    done = task_tools.tasks_confirm_pending()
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
    assert cancelled["proposed"] is True
    assert reminder_tools.reminders_list()["count"] == 2
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["count"] == 2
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
    assert result["proposed"] is True
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["count"] == 1
    listed = reminder_tools.reminders_list()
    assert listed["count"] == 1
    assert "study" in listed["jobs"][0]["payload"]["message"].lower()


def test_list_tools_scope_to_a_local_day(tmp_path):
    """Live bug: "Do I need to go to college today?" listed every reminder.
    The model names the day (YYYY-MM-DD); the host filters by timestamp
    in the user's timezone, across the UTC midnight boundary."""
    from agents.tool_grounding import (
        reminders_list_confirmation,
        tasks_list_confirmation,
    )

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    reminder_tools.reminders_propose(
        message="You need to prepare to go to college",
        due_type="absolute",
        local_datetime="2026-12-14T17:30:00",
    )
    task_tools.tasks_confirm_pending()
    # 21:00 local on the 15th is 00:00Z on the 16th — must still be the 15th.
    # (December: far from the real clock so labels are dates, not "today".)
    task_tools.tasks_propose_deadline(
        title="See Resident Evil with Thomy",
        due_type="absolute",
        local_datetime="2026-12-15T21:00:00",
    )
    task_tools.tasks_confirm_pending()

    today = reminder_tools.reminders_list(local_date="2026-12-14")
    assert today["count"] == 1
    assert today["jobs"][0]["title"] == "You need to prepare to go to college"
    assert today["jobs"][0]["local_label"].endswith("17:30")
    assert today["local_date"] == "2026-12-14"

    tomorrow = reminder_tools.reminders_list(local_date="2026-12-15")
    assert [j["title"] for j in tomorrow["jobs"]] == [
        "See Resident Evil with Thomy"
    ]
    assert reminder_tools.reminders_list(local_date="2026-12-16")["count"] == 0
    assert reminder_tools.reminders_list()["count"] == 2

    tasks_tomorrow = task_tools.tasks_list(local_date="2026-12-15")
    assert [t["title"] for t in tasks_tomorrow["tasks"]] == [
        "See Resident Evil with Thomy"
    ]
    assert task_tools.tasks_list(local_date="2026-12-14")["count"] == 0

    # Grounded speech names the scope instead of "pending reminders".
    spoken = reminders_list_confirmation(today)
    assert spoken.startswith("Your reminders for ")
    assert "prepare to go to college" in spoken
    empty = reminders_list_confirmation(
        reminder_tools.reminders_list(local_date="2026-12-16")
    )
    assert empty == "No reminders for December 16, 2026."
    assert tasks_list_confirmation(
        task_tools.tasks_list(local_date="2026-12-14")
    ) == "No tasks due December 14, 2026."
