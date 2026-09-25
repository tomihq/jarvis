"""Condition-based delayed job scheduler.

Runs in a daemon thread. Sleeps until the next fire_at or a notify().
Does not call agents, TTS, or mutate Tasks — only DelayedJobStore.

Delivery semantics: at-least-once (emit event, then mark triggered).
A crash between emit and mark may re-fire on restart via fire_once.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Callable

from scheduling.events import ReminderTriggered
from state.delayed_job_store import DelayedJobStore
from state.models import DelayedJob
from state.task_store import TaskStore


OnTrigger = Callable[[ReminderTriggered], None]


def _parse_fire_at(fire_at: str) -> float:
    """Return unix timestamp for an ISO fire_at string."""
    stamp = datetime.fromisoformat(fire_at)
    if stamp.tzinfo is None:
        stamp = stamp.astimezone()
    return stamp.timestamp()


def _short(job_id: str) -> str:
    return job_id[:8] if job_id else "?"


class DelayedJobService:
    def __init__(
        self,
        store: DelayedJobStore,
        *,
        on_trigger: OnTrigger,
        task_store: TaskStore | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.store = store
        self._on_trigger = on_trigger
        self._task_store = task_store
        self._clock = clock or time.time
        self._condition = threading.Condition()
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        removed = self.reconcile()
        if removed:
            print(
                f"[reminder] reconcile: dropped {len(removed)} "
                f"obsolete job(s)"
            )
        # on_missed=fire_once: pending jobs already due emit once now.
        missed = self.process_missed()
        if missed:
            print(f"[reminder] startup: fired {missed} missed job(s)")
        pending = self.store.list_pending()
        print(
            f"[reminder] scheduler started "
            f"({len(pending)} pending)"
        )
        self._running = True
        self._thread = threading.Thread(
            target=self._run,
            name="jarvis-delayed-jobs",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, timeout: float = 3.0) -> None:
        print("[reminder] scheduler stopping...")
        with self._condition:
            self._running = False
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        print("[reminder] scheduler stopped")

    def notify_jobs_changed(self) -> None:
        with self._condition:
            self._condition.notify_all()

    def schedule(self, job: DelayedJob) -> DelayedJob:
        """Register an already-persisted job and wake the worker."""
        self.notify_jobs_changed()
        return job

    def cancel(self, job_id: str) -> DelayedJob | None:
        job = self.store.cancel(job_id)
        if job is not None:
            print(
                f"[reminder] CANCEL id={_short(job_id)} "
                f"status={job.status}"
            )
        self.notify_jobs_changed()
        return job

    def cancel_for_task(self, task_id: str) -> list[DelayedJob]:
        cancelled = self.store.cancel_for_task(task_id)
        if cancelled:
            ids = ", ".join(_short(j.id) for j in cancelled)
            print(
                f"[reminder] CANCEL for task={_short(task_id)} "
                f"jobs=[{ids}]"
            )
            self.notify_jobs_changed()
        return cancelled

    def reconcile(self) -> list[DelayedJob]:
        """Drop pending jobs whose linked Task is missing or not open.

        Read-only wrt Tasks. Mutates only DelayedJobStore.
        """
        removed: list[DelayedJob] = []
        if self._task_store is None:
            return removed
        self._task_store.reload()
        for job in list(self.store.list_pending()):
            if not job.task_id:
                continue
            task = self._task_store.get(job.task_id)
            if task is None or task.status != "open":
                cancelled = self.store.cancel(job.id)
                if cancelled is not None:
                    removed.append(cancelled)
                    reason = (
                        "missing"
                        if task is None
                        else f"status={task.status}"
                    )
                    print(
                        f"[reminder] reconcile drop "
                        f"id={_short(job.id)} task={reason}"
                    )
        return removed

    def _run(self) -> None:
        while True:
            with self._condition:
                if not self._running:
                    return

                job = self.store.next_pending()
                if job is None:
                    print("[reminder] idle (no pending jobs)")
                    self._condition.wait()
                    continue

                now = self._clock()
                fire_ts = _parse_fire_at(job.fire_at)
                timeout = fire_ts - now
                if timeout > 0:
                    msg = (
                        job.payload.get("message", "")
                        if isinstance(job.payload, dict)
                        else ""
                    )
                    preview = str(msg)[:48]
                    print(
                        f"[reminder] WAIT id={_short(job.id)} "
                        f"fire_at={job.fire_at} "
                        f"in={timeout:.1f}s "
                        f"msg={preview!r}"
                    )
                    self._condition.wait(timeout=timeout)
                    continue

                # Due: leave the Condition lock before I/O / callbacks.
                due_id = job.id

            self._trigger_due(due_id)

    def _trigger_due(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None or job.status != "pending":
            return

        # Caso C: do not deliver if linked Task is already done/missing.
        if job.task_id and self._task_store is not None:
            self._task_store.reload()
            task = self._task_store.get(job.task_id)
            if task is None or task.status != "open":
                reason = (
                    "missing"
                    if task is None
                    else f"status={task.status}"
                )
                print(
                    f"[reminder] SKIP id={_short(job.id)} "
                    f"(task {reason}) — cancel, no dispatch"
                )
                self.store.cancel(job.id)
                return

        event = ReminderTriggered(
            job_id=job.id,
            type=job.type,
            payload=dict(job.payload),
            require_unlocked=job.require_unlocked,
            require_user_present=job.require_user_present,
            task_id=job.task_id,
        )
        msg = str(event.payload.get("message") or "")[:64]
        print(
            f"[reminder] FIRE id={_short(job.id)} "
            f"→ queue  msg={msg!r}"
        )
        # At-least-once: emit first, then mark. Crash between these steps
        # may re-fire on restart (preferred over silently losing reminders).
        self._on_trigger(event)
        self.store.mark_triggered(job.id)
        print(
            f"[reminder] marked triggered id={_short(job.id)}"
        )

    def process_missed(self) -> int:
        """Fire pending jobs with fire_at <= now once (startup recovery).

        Same path as a live trigger: Task check, emit, mark triggered.
        Returns how many jobs were marked triggered.
        """
        count = 0
        now = self._clock()
        for job in list(self.store.list_pending()):
            if _parse_fire_at(job.fire_at) > now:
                continue
            print(
                f"[reminder] missed id={_short(job.id)} "
                f"fire_at={job.fire_at} — fire_once"
            )
            self._trigger_due(job.id)
            after = self.store.get(job.id)
            if after is not None and after.status == "triggered":
                count += 1
        return count
