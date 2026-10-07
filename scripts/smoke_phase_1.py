#!/usr/bin/env python3
"""Non-interactive smoke for phase 1 (operational trust).

Uses JARVIS_DATA_ROOT / JARVIS_CONFIG_ROOT tmp — no voice.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-smoke1-"))
    os.environ["JARVIS_DATA_ROOT"] = str(tmp / "data")
    os.environ["JARVIS_CONFIG_ROOT"] = str(tmp / "config")
    os.environ["JARVIS_PROFILE"] = "smoke1"

    # Re-bind profile paths after env is set.
    import config

    config.apply_profile("smoke1")
    config.ensure_dirs()

    from scheduling.delivery import try_deliver_reminder
    from scheduling.events import ReminderTriggered
    from state.delivery_ledger import DeliveryLedger
    from state.jarvis_state import JarvisState
    from state.task_reminder_use_cases import create_task_with_reminder

    state = JarvisState.create(bind_session_history=False)
    fire_at = (
        datetime.now(timezone.utc) + timedelta(minutes=2)
    ).isoformat()
    task, job = create_task_with_reminder(
        state.tasks,
        state.delayed_jobs,
        title="take water",
        message="take water",
        fire_at=fire_at,
        source="smoke",
    )
    assert task.id and job.id
    print(f"created task={task.id[:8]} job={job.id[:8]}")

    ledger = state.delivery_ledger
    assert ledger is not None
    event = ReminderTriggered(
        job_id=job.id,
        type="reminder",
        payload={"message": "take water"},
        require_unlocked=False,
        require_user_present=False,
        task_id=task.id,
    )
    spoken: list[str] = []
    assert try_deliver_reminder(event, speak=spoken.append, ledger=ledger)
    assert len(spoken) == 1
    spoken.clear()
    assert try_deliver_reminder(event, speak=spoken.append, ledger=ledger)
    assert spoken == [], "duplicate speak must be ledger-skipped"
    print("ledger skip OK")

    pending_path = config.TASKS_DIR / "pending_confirm.json"
    state.session.set_pending_confirmation(
        {
            "kind": "task_with_reminder",
            "title": "orphan",
            "ask": "Create orphan?",
            "due_utc": fire_at,
            "local_label": "later",
        }
    )
    assert pending_path.exists()
    state.reset_session()
    notice = state.pop_session_notice()
    assert notice == "Cancelled the pending proposal."
    assert not pending_path.exists()
    assert state.session.pending_confirmation is None
    print(f"orphan confirm notice OK: {notice!r}")
    print(f"✓ smoke-phase-1 OK ({tmp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
