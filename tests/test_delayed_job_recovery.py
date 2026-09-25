"""Startup recovery: missed jobs, reconcile after restart."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from scheduling.delayed_job_service import DelayedJobService
from state.delayed_job_store import DelayedJobStore
from state.task_store import TaskStore


def _past() -> str:
    return (
        datetime.now(timezone.utc) - timedelta(minutes=5)
    ).isoformat()


def _future() -> str:
    return (
        datetime.now(timezone.utc) + timedelta(hours=1)
    ).isoformat()


def test_restart_fires_missed_pending_once(tmp_path):
    path = tmp_path / "jobs.json"
    store = DelayedJobStore(path)
    job = store.create(
        fire_at=_past(),
        payload={"message": "missed while down"},
    )
    # Simulate restart with a fresh store + service.
    store2 = DelayedJobStore(path)
    events: list = []
    svc = DelayedJobService(store2, on_trigger=events.append)
    svc.start()
    assert len(events) == 1
    assert events[0].job_id == job.id
    assert store2.get(job.id).status == "triggered"
    # Second start / process_missed must not re-fire triggered jobs.
    events.clear()
    svc.process_missed()
    assert events == []
    svc.stop()


def test_restart_drops_job_for_completed_task(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task = tasks.create("Old")
    job = jobs.create(
        fire_at=_future(),
        payload={"message": "x"},
        task_id=task.id,
    )
    tasks.complete(task.id)

    tasks2 = TaskStore(tmp_path / "tasks.json")
    jobs2 = DelayedJobStore(tmp_path / "jobs.json")
    svc = DelayedJobService(
        jobs2,
        on_trigger=lambda e: None,
        task_store=tasks2,
    )
    removed = svc.reconcile()
    assert any(j.id == job.id for j in removed)
    assert jobs2.get(job.id).status == "cancelled"


def test_restart_drops_job_for_missing_task(tmp_path):
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    job = jobs.create(
        fire_at=_future(),
        payload={"message": "orphan"},
        task_id="does-not-exist",
    )
    tasks = TaskStore(tmp_path / "tasks.json")
    svc = DelayedJobService(
        jobs,
        on_trigger=lambda e: None,
        task_store=tasks,
    )
    removed = svc.reconcile()
    assert len(removed) == 1
    assert jobs.get(job.id).status == "cancelled"


def test_restart_keeps_pending_for_open_task(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task = tasks.create("Still open")
    job = jobs.create(
        fire_at=_future(),
        payload={"message": "keep"},
        task_id=task.id,
    )
    tasks2 = TaskStore(tmp_path / "tasks.json")
    jobs2 = DelayedJobStore(tmp_path / "jobs.json")
    svc = DelayedJobService(
        jobs2,
        on_trigger=lambda e: None,
        task_store=tasks2,
    )
    assert svc.reconcile() == []
    assert jobs2.get(job.id).status == "pending"
