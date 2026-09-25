"""Shared-state data models. Owned by Jarvis, not by any agent."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


MemoryKind = Literal["preference", "decision", "fact", "project"]
TaskStatus = Literal["open", "done", "cancelled"]
ResolveStatus = Literal["matched", "ambiguous", "none"]


@dataclass
class MemoryEntry:
    id: str
    kind: MemoryKind
    content: str
    tags: list[str] = field(default_factory=list)
    source: str = "unknown"
    created_at: str = ""
    always_inject: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MemoryEntry:
        return cls(
            id=str(data["id"]),
            kind=data["kind"],
            content=str(data["content"]),
            tags=list(data.get("tags") or []),
            source=str(data.get("source") or "unknown"),
            created_at=str(data.get("created_at") or ""),
            always_inject=bool(data.get("always_inject", False)),
        )


@dataclass
class Task:
    id: str
    title: str
    status: TaskStatus = "open"
    due: str | None = None
    tags: list[str] = field(default_factory=list)
    plan_id: str | None = None
    source: str = "unknown"
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Task:
        return cls(
            id=str(data["id"]),
            title=str(data["title"]),
            status=data.get("status") or "open",
            due=data.get("due"),
            tags=list(data.get("tags") or []),
            plan_id=data.get("plan_id"),
            source=str(data.get("source") or "unknown"),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            completed_at=data.get("completed_at"),
        )


@dataclass
class ResolveResult:
    status: ResolveStatus
    task: Task | None = None
    candidates: list[Task] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "task": self.task.to_dict() if self.task else None,
            "candidates": [t.to_dict() for t in self.candidates],
        }


@dataclass
class Plan:
    """Minimal plan grouping. Stub for v1 — no agent tools yet."""

    id: str
    title: str
    task_ids: list[str] = field(default_factory=list)
    status: str = "open"
    source: str = "unknown"
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        return cls(
            id=str(data["id"]),
            title=str(data["title"]),
            task_ids=list(data.get("task_ids") or []),
            status=str(data.get("status") or "open"),
            source=str(data.get("source") or "unknown"),
            created_at=str(data.get("created_at") or ""),
        )
