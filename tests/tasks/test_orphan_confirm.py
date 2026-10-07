"""Pending confirmation persist + reset clears without ghost task."""

from __future__ import annotations

from state.jarvis_state import JarvisState
from state.pending_confirm_store import PendingConfirmStore
from state.session_memory import SessionMemory


def test_pending_confirm_persists_and_clears(tmp_path):
    path = tmp_path / "pending_confirm.json"
    mem = SessionMemory()
    mem.attach_pending_store(path)
    mem.set_pending_confirmation(
        {
            "kind": "task_with_reminder",
            "title": "water",
            "ask": "Remind you about water?",
            "due_utc": "2099-01-01T12:00:00+00:00",
            "local_label": "2099-01-01 09:00",
        }
    )
    assert path.exists()
    loaded = PendingConfirmStore(path).load()
    assert loaded is not None
    assert loaded["title"] == "water"

    mem.clear_pending_confirmation()
    assert not path.exists()
    assert mem.pending_confirmation is None


def test_reset_discards_pending_and_sets_notice(tmp_path):
    path = tmp_path / "pending_confirm.json"
    tasks = tmp_path / "tasks.json"
    jobs = tmp_path / "jobs.json"
    state = JarvisState.create(
        tasks_path=tasks,
        delayed_jobs_path=jobs,
        plans_path=tmp_path / "plans.json",
        ltm_path=tmp_path / "ltm.json",
        pending_confirm_path=path,
        delivery_ledger=__import__(
            "state.delivery_ledger", fromlist=["DeliveryLedger"]
        ).DeliveryLedger(tmp_path / "ledger.json"),
        bind_session_history=False,
    )
    state.session.set_pending_confirmation(
        {
            "kind": "reminder",
            "message": "nudge",
            "ask": "Nudge you?",
            "due_utc": "2099-01-01T12:00:00+00:00",
            "local_label": "soon",
        }
    )
    assert path.exists()
    assert state.session.pending_confirmation is not None

    state.reset_session()
    assert state.session.pending_confirmation is None
    assert not path.exists()
    notice = state.pop_session_notice()
    assert notice == "Cancelled the pending proposal."
    # No ghost task created.
    assert state.tasks.list() == []
    assert state.pop_session_notice() is None
