"""Persistent delayed jobs. Independent of TaskStore — no cross-calls.

Matching / NL belongs elsewhere. This store only does structural CRUD.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from state.models import DelayedJob, DelayedJobStatus


class DelayedJobStore:
    def __init__(self, path: Path):
        self.path = path
        self._jobs: list[DelayedJob] = []
        self._load()

    def create(
        self,
        *,
        type: str = "reminder",
        fire_at: str,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
        require_unlocked: bool = True,
        require_user_present: bool = False,
        job_id: str | None = None,
    ) -> DelayedJob:
        now = datetime.now().astimezone().isoformat()
        job = DelayedJob(
            id=job_id or str(uuid.uuid4()),
            type=type,
            fire_at=fire_at,
            payload=dict(payload or {}),
            task_id=task_id,
            status="pending",
            created_at=now,
            require_unlocked=require_unlocked,
            require_user_present=require_user_present,
        )
        self._jobs.append(job)
        self._save()
        return job

    def get(self, job_id: str) -> DelayedJob | None:
        for job in self._jobs:
            if job.id == job_id:
                return job
        return None

    def list(
        self,
        *,
        status: DelayedJobStatus | None = None,
    ) -> list[DelayedJob]:
        if status is None:
            return list(self._jobs)
        return [j for j in self._jobs if j.status == status]

    def list_pending(self) -> list[DelayedJob]:
        return self.list(status="pending")

    def delete(self, job_id: str) -> bool:
        before = len(self._jobs)
        self._jobs = [j for j in self._jobs if j.id != job_id]
        if len(self._jobs) == before:
            return False
        self._save()
        return True

    def cancel(self, job_id: str) -> DelayedJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        if job.status == "pending":
            job.status = "cancelled"
            self._save()
        return job

    def cancel_for_task(self, task_id: str) -> list[DelayedJob]:
        """Cancel all pending jobs linked to task_id."""
        cancelled: list[DelayedJob] = []
        for job in self._jobs:
            if job.task_id == task_id and job.status == "pending":
                job.status = "cancelled"
                cancelled.append(job)
        if cancelled:
            self._save()
        return cancelled

    def mark_triggered(self, job_id: str) -> DelayedJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        if job.status == "pending":
            job.status = "triggered"
            self._save()
        return job

    def reschedule(self, job_id: str, fire_at: str) -> DelayedJob | None:
        """Set a new fire_at and return the job to pending.

        Used after a reminder already fired (triggered) or to move a
        still-pending notify. Cancelled jobs cannot be rescheduled.
        Does not touch Tasks.
        """
        job = self.get(job_id)
        if job is None:
            return None
        if job.status == "cancelled":
            return None
        job.fire_at = fire_at
        job.status = "pending"
        self._save()
        return job

    def list_for_task(
        self,
        task_id: str,
        *,
        include_cancelled: bool = False,
    ) -> list[DelayedJob]:
        out: list[DelayedJob] = []
        for job in self._jobs:
            if job.task_id != task_id:
                continue
            if not include_cancelled and job.status == "cancelled":
                continue
            out.append(job)
        return out

    def next_pending(self) -> DelayedJob | None:
        pending = self.list_pending()
        if not pending:
            return None
        return min(pending, key=lambda j: j.fire_at)

    def reload(self) -> None:
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._jobs = []
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        items = raw.get("jobs", raw if isinstance(raw, list) else [])
        self._jobs = [DelayedJob.from_dict(item) for item in items]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "jobs": [j.to_dict() for j in self._jobs],
        }
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
