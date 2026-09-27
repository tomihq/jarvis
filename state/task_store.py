"""Structured task state. Not conversational memory; not owned by agents.

Matching is casefold substring only — no language, stopwords, or NL semantics.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from state.models import Task, TaskStatus
from features.plain_text import plain_title


class TaskStore:
    def __init__(self, path: Path):
        self.path = path
        self._tasks: list[Task] = []
        self._load()

    def create(
        self,
        title: str,
        *,
        due: str | None = None,
        tags: list[str] | None = None,
        plan_id: str | None = None,
        source: str = "unknown",
    ) -> Task:
        now = datetime.now().astimezone().isoformat()
        cleaned = plain_title(title)
        if not cleaned:
            cleaned = (title or "").strip() or "untitled"
        task = Task(
            id=str(uuid.uuid4()),
            title=cleaned,
            status="open",
            due=due,
            tags=list(tags or []),
            plan_id=plan_id,
            source=source,
            created_at=now,
            updated_at=now,
        )
        self._tasks.append(task)
        self._save()
        return task

    def create_many(
        self,
        titles: list[str],
        *,
        tags: list[str] | None = None,
        plan_id: str | None = None,
        source: str = "unknown",
    ) -> list[Task]:
        return [
            self.create(
                title,
                tags=tags,
                plan_id=plan_id,
                source=source,
            )
            for title in titles
            if title and title.strip()
        ]

    def list(
        self,
        *,
        status: TaskStatus | None = "open",
    ) -> list[Task]:
        if status is None:
            return list(self._tasks)
        return [t for t in self._tasks if t.status == status]

    def get(self, task_id: str) -> Task | None:
        for task in self._tasks:
            if task.id == task_id:
                return task
        return None

    def find(
        self,
        *,
        title_contains: str | None = None,
        tag: str | None = None,
        status: TaskStatus | None = "open",
    ) -> list[Task]:
        """Structural filter. Substrings are casefold containment — no NL."""
        pool = self.list(status=status)
        out: list[Task] = []

        needle = (
            title_contains.casefold().strip()
            if title_contains
            else None
        )
        tag_needle = tag.casefold().strip() if tag else None

        for task in pool:
            if needle:
                hay = " ".join(
                    [task.title, *task.tags, task.due or ""]
                ).casefold()
                if needle not in hay:
                    continue
            if tag_needle:
                if tag_needle not in (t.casefold() for t in task.tags):
                    continue
            out.append(task)

        return out

    def update(
        self,
        task_id: str,
        *,
        title: str | None = None,
        due: str | None = None,
        tags: list[str] | None = None,
        status: TaskStatus | None = None,
    ) -> Task | None:
        task = self.get(task_id)
        if task is None:
            return None
        if title is not None:
            task.title = title.strip()
        if due is not None:
            task.due = due or None
        if tags is not None:
            task.tags = list(tags)
        if status is not None:
            task.status = status
            if status == "done" and not task.completed_at:
                task.completed_at = datetime.now().astimezone().isoformat()
            if status != "done":
                task.completed_at = None
        task.updated_at = datetime.now().astimezone().isoformat()
        self._save()
        return task

    def complete(self, task_id: str) -> Task | None:
        return self.update(task_id, status="done")

    def cancel(self, task_id: str) -> Task | None:
        return self.update(task_id, status="cancelled")

    def reload(self) -> None:
        """Re-read from disk (other process/session may have written)."""
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._tasks = []
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        items = raw.get("tasks", raw if isinstance(raw, list) else [])
        self._tasks = [Task.from_dict(item) for item in items]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "tasks": [t.to_dict() for t in self._tasks],
        }
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
