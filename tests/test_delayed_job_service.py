"""Tests for DelayedJobService Condition scheduling (no busy-wait)."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

from scheduling.delayed_job_service import DelayedJobService
from scheduling.events import ReminderTriggered
from state.delayed_job_store import DelayedJobStore
from state.task_store import TaskStore


def _iso(seconds_from_now: float) -> str:
    return (
        datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)
    ).isoformat()


def test_no_jobs_blocks_until_stop(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    events: list[ReminderTriggered] = []
    svc = DelayedJobService(store, on_trigger=events.append)
    svc.start()
    time.sleep(0.15)
    assert events == []
    svc.stop()
    assert svc._thread is None or not svc._thread.is_alive()


def test_future_job_fires_at_fire_at(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    events: list[ReminderTriggered] = []
    fired = threading.Event()

    def on_trigger(event):
        events.append(event)
        fired.set()

    svc = DelayedJobService(store, on_trigger=on_trigger)
    svc.start()
    job = store.create(
        fire_at=_iso(0.25),
        payload={"message": "soon"},
    )
    svc.notify_jobs_changed()
    assert fired.wait(timeout=2.0)
    assert len(events) == 1
    assert events[0].job_id == job.id
    assert store.get(job.id).status == "triggered"
    svc.stop()


def test_earlier_job_notify_recalculates(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    events: list[ReminderTriggered] = []
    fired = threading.Event()

    def on_trigger(event):
        events.append(event)
        fired.set()

    svc = DelayedJobService(store, on_trigger=on_trigger)
    svc.start()
    store.create(
        fire_at=_iso(5.0),
        payload={"message": "late"},
    )
    svc.notify_jobs_changed()
    time.sleep(0.05)
    early = store.create(
        fire_at=_iso(0.2),
        payload={"message": "early"},
    )
    svc.notify_jobs_changed()
    assert fired.wait(timeout=2.0)
    assert events[0].job_id == early.id
    svc.stop()


def test_due_job_fires_immediately(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    events: list = []
    store.create(
        fire_at=_iso(-1.0),
        payload={"message": "missed"},
    )
    svc = DelayedJobService(store, on_trigger=events.append)
    # start() runs process_missed
    svc.start()
    time.sleep(0.1)
    assert len(events) == 1
    assert events[0].payload["message"] == "missed"
    svc.stop()


def test_multiple_jobs_nearest_first(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    events: list[ReminderTriggered] = []
    order = threading.Event()
    count = {"n": 0}
    lock = threading.Lock()

    def on_trigger(event):
        with lock:
            events.append(event)
            count["n"] += 1
            if count["n"] >= 2:
                order.set()

    svc = DelayedJobService(store, on_trigger=on_trigger)
    first = store.create(
        fire_at=_iso(0.15),
        payload={"message": "first"},
    )
    second = store.create(
        fire_at=_iso(0.35),
        payload={"message": "second"},
    )
    svc.start()
    assert order.wait(timeout=3.0)
    assert [e.job_id for e in events] == [first.id, second.id]
    svc.stop()


def test_complete_task_cancels_before_fire(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    events: list = []
    task = tasks.create("Study")
    job = jobs.create(
        fire_at=_iso(0.4),
        payload={"message": "study"},
        task_id=task.id,
    )
    svc = DelayedJobService(
        jobs,
        on_trigger=events.append,
        task_store=tasks,
    )
    svc.start()
    tasks.complete(task.id)
    jobs.cancel_for_task(task.id)
    svc.notify_jobs_changed()
    time.sleep(0.6)
    assert events == []
    assert jobs.get(job.id).status == "cancelled"
    svc.stop()


def test_race_complete_vs_trigger_caso_c(tmp_path):
    """Task completed before trigger check → no ReminderTriggered.

    Documents the domain invariant for Caso C (not a real JSON TX).
    """
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    events: list = []
    task = tasks.create("Race")
    job = jobs.create(
        fire_at=_iso(-0.01),
        payload={"message": "race"},
        task_id=task.id,
    )
    svc = DelayedJobService(
        jobs,
        on_trigger=events.append,
        task_store=tasks,
    )
    # Complete before process_missed / trigger path.
    tasks.complete(task.id)
    svc.process_missed()
    assert events == []
    assert jobs.get(job.id).status == "cancelled"
    svc.stop()


def test_reconcile_drops_completed_task_jobs(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task = tasks.create("Done soon")
    job = jobs.create(
        fire_at=_iso(3600),
        payload={"message": "x"},
        task_id=task.id,
    )
    tasks.complete(task.id)
    svc = DelayedJobService(
        jobs,
        on_trigger=lambda e: None,
        task_store=tasks,
    )
    removed = svc.reconcile()
    assert len(removed) == 1
    assert jobs.get(job.id).status == "cancelled"


def test_reconcile_keeps_open_task_jobs(tmp_path):
    tasks = TaskStore(tmp_path / "tasks.json")
    jobs = DelayedJobStore(tmp_path / "jobs.json")
    task = tasks.create("Open")
    job = jobs.create(
        fire_at=_iso(3600),
        payload={"message": "x"},
        task_id=task.id,
    )
    svc = DelayedJobService(
        jobs,
        on_trigger=lambda e: None,
        task_store=tasks,
    )
    assert svc.reconcile() == []
    assert jobs.get(job.id).status == "pending"


def test_stop_wakes_worker(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    svc = DelayedJobService(store, on_trigger=lambda e: None)
    svc.start()
    t0 = time.monotonic()
    svc.stop(timeout=2.0)
    assert time.monotonic() - t0 < 1.5
