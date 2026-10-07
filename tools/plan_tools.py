"""Minimal plan grouping tools over PlanStore."""

from __future__ import annotations

from state.plan_store import PlanStore

_plans: PlanStore | None = None
_default_source: str = "general"


def bind(plans: PlanStore, source: str = "general") -> None:
    global _plans, _default_source
    _plans = plans
    _default_source = source


def _store() -> PlanStore:
    if _plans is None:
        raise RuntimeError("Plan store is not bound")
    return _plans


def plan_create(title: str, task_ids: str | None = None) -> dict:
    """
    Create a plan to group related tasks / specialist work.

    Args:
        title: Short plan title.
        task_ids: Optional comma-separated task ids to attach.
    """
    name = (title or "").strip()
    if not name:
        return {"ok": False, "error": "title is required"}
    ids = [
        t.strip()
        for t in (task_ids or "").split(",")
        if t.strip()
    ]
    plan = _store().create(
        name,
        task_ids=ids,
        source=_default_source,
    )
    return {"ok": True, "plan": plan.to_dict()}


def plan_list() -> dict:
    """List open plans for this profile."""
    plans = _store().list()
    return {
        "ok": True,
        "count": len(plans),
        "plans": [p.to_dict() for p in plans],
    }


def plan_add_task(plan_id: str, task_id: str) -> dict:
    """
    Attach an existing task id to a plan.

    Args:
        plan_id: Plan id.
        task_id: Task id to add.
    """
    pid = (plan_id or "").strip()
    tid = (task_id or "").strip()
    if not pid or not tid:
        return {"ok": False, "error": "plan_id and task_id are required"}
    plan = _store().add_task(pid, tid)
    if plan is None:
        return {"ok": False, "error": "plan not found"}
    return {"ok": True, "plan": plan.to_dict()}
