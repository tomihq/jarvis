"""Unit tests for DelayedJobStore CRUD and persistence."""

from state.delayed_job_store import DelayedJobStore


def test_create_get_list_pending(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    job = store.create(
        fire_at="2026-09-25T19:00:00-03:00",
        payload={"message": "run"},
        task_id="task-1",
    )
    assert job.status == "pending"
    assert store.get(job.id) is not None
    assert len(store.list_pending()) == 1


def test_mark_triggered(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    job = store.create(
        fire_at="2026-09-25T19:00:00-03:00",
        payload={"message": "x"},
    )
    marked = store.mark_triggered(job.id)
    assert marked is not None
    assert marked.status == "triggered"
    assert store.list_pending() == []


def test_cancel_and_cancel_for_task(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    a = store.create(
        fire_at="2026-09-25T19:00:00-03:00",
        payload={"message": "a"},
        task_id="t1",
    )
    store.create(
        fire_at="2026-09-25T20:00:00-03:00",
        payload={"message": "b"},
        task_id="t2",
    )
    cancelled = store.cancel_for_task("t1")
    assert len(cancelled) == 1
    assert cancelled[0].id == a.id
    assert store.get(a.id).status == "cancelled"
    assert len(store.list_pending()) == 1


def test_delete(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    job = store.create(
        fire_at="2026-09-25T19:00:00-03:00",
        payload={"message": "x"},
    )
    assert store.delete(job.id) is True
    assert store.get(job.id) is None


def test_persistence_after_restart(tmp_path):
    path = tmp_path / "jobs.json"
    store = DelayedJobStore(path)
    job = store.create(
        fire_at="2026-09-25T19:00:00-03:00",
        payload={"message": "persist"},
        task_id="t1",
    )
    other = DelayedJobStore(path)
    loaded = other.get(job.id)
    assert loaded is not None
    assert loaded.payload["message"] == "persist"
    assert loaded.task_id == "t1"


def test_next_pending_earliest(tmp_path):
    store = DelayedJobStore(tmp_path / "jobs.json")
    store.create(
        fire_at="2026-09-25T20:00:00-03:00",
        payload={"message": "late"},
    )
    early = store.create(
        fire_at="2026-09-25T18:00:00-03:00",
        payload={"message": "early"},
    )
    nxt = store.next_pending()
    assert nxt is not None
    assert nxt.id == early.id
