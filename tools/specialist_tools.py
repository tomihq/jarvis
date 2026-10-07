"""Coordinator tools: ask_specialist (sync) and run_job (async)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from agents.model_router import SPECIALIST_ROLES, ModelRouter
from agents.specialist import run_specialist
from state.delayed_job_store import DelayedJobStore

_cfg: dict = {}
_all_tools: dict | None = None
_jobs: DelayedJobStore | None = None
_service: Any = None
_router: ModelRouter | None = None


def bind(
    cfg: dict,
    *,
    tools: dict,
    delayed_jobs: DelayedJobStore,
    service: Any = None,
    router: ModelRouter | None = None,
) -> None:
    global _cfg, _all_tools, _jobs, _service, _router
    _cfg = dict(cfg or {})
    _all_tools = tools
    _jobs = delayed_jobs
    _service = service
    _router = router or ModelRouter(_cfg)


def _require_bound() -> None:
    if _all_tools is None or _jobs is None:
        raise RuntimeError("specialist tools are not bound")


def ask_specialist(role: str, brief: str) -> dict:
    """
    Ask a sandboxed specialist now (sync). Returns a summary for you to speak.

    Roles: code | research | write. Specialists cannot control the PC,
    Spotify, TV, or create tasks. They may web_search and read memory.

    Args:
        role: code, research, or write.
        brief: Clear instructions / question for the specialist.
    """
    _require_bound()
    result = run_specialist(
        role=role,
        brief=brief,
        cfg=_cfg,
        tools=_all_tools or {},
        router=_router,
    )
    return result


def run_job(role: str, brief: str, delay_seconds: float = 0) -> dict:
    """
    Schedule a specialist job asynchronously. Jarvis will speak the result later.

    Use for longer work so the voice loop is not blocked.
    Roles: code | research | write.

    Args:
        role: code, research, or write.
        brief: Instructions for the specialist.
        delay_seconds: Optional delay before starting (default 0 = ASAP).
    """
    _require_bound()
    role_norm = (role or "").strip().lower()
    if role_norm not in SPECIALIST_ROLES:
        return {
            "ok": False,
            "error": f"role must be one of {sorted(SPECIALIST_ROLES)}",
        }
    text = (brief or "").strip()
    if not text:
        return {"ok": False, "error": "brief is required"}

    try:
        delay = max(0.0, float(delay_seconds))
    except (TypeError, ValueError):
        delay = 0.0

    fire_at = (
        datetime.now(timezone.utc) + timedelta(seconds=delay)
    ).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    assert _jobs is not None
    job = _jobs.create(
        type="specialist_job",
        fire_at=fire_at,
        payload={
            "role": role_norm,
            "brief": text,
            "message": f"specialist {role_norm} job",
        },
        require_unlocked=True,
        require_user_present=False,
    )
    if _service is not None:
        _service.notify_jobs_changed()

    return {
        "ok": True,
        "queued": True,
        "job_id": job.id,
        "role": role_norm,
        "fire_at": fire_at,
        "ask": (
            f"I'll pass that to your {role_norm} agent and let you know."
        ),
    }


def execute_specialist_job_payload(
    payload: dict,
    *,
    cfg: dict | None = None,
    tools: dict | None = None,
    router: ModelRouter | None = None,
) -> dict:
    """Host entry for DelayedJob type=specialist_job (no agent voice loop)."""
    role = str((payload or {}).get("role") or "")
    brief = str((payload or {}).get("brief") or "")
    return run_specialist(
        role=role,
        brief=brief,
        cfg=cfg if cfg is not None else _cfg,
        tools=tools if tools is not None else (_all_tools or {}),
        router=router or _router or ModelRouter(cfg or _cfg),
    )
