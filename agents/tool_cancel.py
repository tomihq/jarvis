"""Cancellation classes for tools. Compensation is never automatic."""

from __future__ import annotations

import json
import os
import signal
import time
from dataclasses import dataclass
from typing import Any, Callable

from state.barge_config import (
    ATOMIC_WAIT_MAX,
    TOOL_ABANDON_TIMEOUT,
    TOOL_GRACE_SIGTERM,
)


@dataclass(frozen=True)
class ToolPolicy:
    effect: str  # none | idempotent | side_effect
    cancel: str  # hard | cooperative | atomic


# Reads can die immediately. Short mutations finish. Long jobs cooperate.
_POLICIES: dict[str, ToolPolicy] = {}

_READ_PREFIXES = (
    "web_search",
    "web_fetch",
    "memory_list",
    "memory_recall",
    "session_search",
    "session_browse",
    "tasks_list",
    "reminders_list",
    "calendar_events",
    "weather",
    "get_current_datetime",
    "system_info",
    "processes",
    "execute_readonly",
    "computer_find",
    "computer_inspect",
    "spotify_now_playing",
    "tv_status",
    "plan_list",
)

_COOPERATIVE = frozenset({"ask_specialist", "run_job"})


def policy_for(name: str) -> ToolPolicy:
    if name in _POLICIES:
        return _POLICIES[name]
    if name in _COOPERATIVE:
        return ToolPolicy("none", "cooperative")
    if name in _READ_PREFIXES:
        return ToolPolicy("none", "hard")
    return ToolPolicy("side_effect", "atomic")


def register_policy(name: str, policy: ToolPolicy) -> None:
    _POLICIES[name] = policy


class CancelToken:
    def __init__(self) -> None:
        self._cancelled = False
        self._at: float | None = None

    def cancel(self) -> None:
        if not self._cancelled:
            self._cancelled = True
            self._at = time.monotonic()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def abandoned(self, *, timeout: float = TOOL_ABANDON_TIMEOUT) -> bool:
        if not self._cancelled or self._at is None:
            return False
        return (time.monotonic() - self._at) >= timeout

    def checkpoint(self) -> bool:
        """Cooperative tools return False at a safe boundary when STOP is up."""
        return not self.cancelled


def not_started_result(name: str) -> dict[str, Any]:
    return {"ok": False, "status": "not_started", "tool": name}


def cancelled_result(
    name: str,
    *,
    completed: list[Any] | None = None,
    remaining: list[Any] | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "status": "cancelled",
        "tool": name,
        "completed": list(completed or []),
        "remaining": list(remaining or []),
    }


def unknown_result(name: str, *, reason: str = "abandoned") -> dict[str, Any]:
    return {
        "ok": False,
        "status": "unknown",
        "reason": reason,
        "tool": name,
    }


def effect_key(name: str, arguments: dict | None) -> str:
    payload = arguments if isinstance(arguments, dict) else {}
    body = json.dumps(payload, sort_keys=True, default=str)
    return f"{name}:{body}"


class EffectLedger:
    """Same key does not run the side effect twice."""

    def __init__(self) -> None:
        self._done: dict[str, Any] = {}

    def already(self, key: str) -> Any | None:
        if key in self._done:
            return self._done[key]
        return None

    def remember(self, key: str, result: Any) -> None:
        self._done[key] = result


effect_ledger = EffectLedger()


def terminate_process_group(pid: int, *, grace: float = TOOL_GRACE_SIGTERM) -> str:
    """SIGTERM the group, then SIGKILL if it is still alive. Returns how it died."""
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "unknown"
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return "terminated"
        time.sleep(0.05)
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return "terminated"
    return "killed"


def settle_tool_result(
    policy: ToolPolicy,
    name: str,
    result: Any,
    token: CancelToken | None,
    *,
    elapsed: float,
) -> Any:
    """Label a result after the call. Never claim cancelled when unknown."""
    if token is None or not token.cancelled:
        return result
    if policy.cancel == "hard":
        return cancelled_result(name)
    if isinstance(result, dict) and result.get("status") == "cancelled":
        return result
    if policy.cancel == "cooperative" and (
        elapsed >= TOOL_ABANDON_TIMEOUT or token.abandoned()
    ):
        return unknown_result(name, reason="abandoned")
    if policy.cancel == "atomic" and elapsed > ATOMIC_WAIT_MAX:
        if not isinstance(result, dict) or result.get("ok") is not True:
            return unknown_result(name, reason="atomic_timeout")
    wrapped = result if isinstance(result, dict) else {"result": result}
    return {
        "ok": wrapped.get("ok", True) if isinstance(wrapped, dict) else True,
        "status": "completed_before_cancel",
        "tool": name,
        "result": result,
    }


def gate_before_launch(token: CancelToken | None, name: str) -> dict[str, Any] | None:
    """If STOP is already up, the call must not start."""
    if token is not None and token.cancelled:
        return not_started_result(name)
    return None
