"""Minimal plan grouping stub. No agent tools in v1."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from state.models import Plan


class PlanStore:
    def __init__(self, path: Path):
        self.path = path
        self._plans: list[Plan] = []
        self._load()

    def create(
        self,
        title: str,
        *,
        task_ids: list[str] | None = None,
        source: str = "unknown",
    ) -> Plan:
        plan = Plan(
            id=str(uuid.uuid4()),
            title=title.strip(),
            task_ids=list(task_ids or []),
            status="open",
            source=source,
            created_at=datetime.now().astimezone().isoformat(),
        )
        self._plans.append(plan)
        self._save()
        return plan

    def list(self) -> list[Plan]:
        return list(self._plans)

    def get(self, plan_id: str) -> Plan | None:
        for plan in self._plans:
            if plan.id == plan_id:
                return plan
        return None

    def add_task(self, plan_id: str, task_id: str) -> Plan | None:
        plan = self.get(plan_id)
        if plan is None:
            return None
        if task_id not in plan.task_ids:
            plan.task_ids.append(task_id)
            self._save()
        return plan

    def _load(self) -> None:
        if not self.path.exists():
            self._plans = []
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        items = raw.get("plans", raw if isinstance(raw, list) else [])
        self._plans = [Plan.from_dict(item) for item in items]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "plans": [p.to_dict() for p in self._plans],
        }
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
