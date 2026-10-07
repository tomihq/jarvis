"""Exclusive shared resources for session actions.

Actions may declare required exclusive resources (e.g. user_confirmation).
Independent actions that do not share a resource may proceed in parallel;
actions that need the same exclusive resource are serialized FIFO.

Tasks/reminders are one consumer — they require USER_CONFIRMATION before
mutating. Other domains can reuse the same coordinator later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4

# Exclusive interaction: only one action may hold the user's confirmation
# channel at a time (propose → revise/confirm/discard).
USER_CONFIRMATION = "user_confirmation"

ConfirmChangeFn = Callable[[dict[str, Any] | None], None]


@dataclass
class ManagedAction:
    id: str
    kind: str
    payload: dict[str, Any]
    ask: str
    requires: frozenset[str]
    status: str  # active | queued | resolved | discarded

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "payload": dict(self.payload),
            "ask": self.ask,
            "requires": sorted(self.requires),
            "status": self.status,
        }


@dataclass
class ActionCoordinator:
    """Tracks exclusive resource holders and a FIFO wait queue."""

    _actions: dict[str, ManagedAction] = field(default_factory=dict)
    _holders: dict[str, str] = field(default_factory=dict)  # resource → action id
    _wait_queue: list[str] = field(default_factory=list)
    on_confirmation_change: ConfirmChangeFn | None = field(
        default=None, repr=False
    )

    def reset(self) -> None:
        self._actions.clear()
        self._holders.clear()
        self._wait_queue.clear()
        self._notify_confirmation()

    def active_for(self, resource: str) -> ManagedAction | None:
        action_id = self._holders.get(resource)
        if not action_id:
            return None
        action = self._actions.get(action_id)
        if action is None or action.status != "active":
            return None
        return action

    def pending_confirmation(self) -> dict[str, Any] | None:
        """Payload of the action currently holding USER_CONFIRMATION."""
        action = self.active_for(USER_CONFIRMATION)
        if action is None:
            return None
        out = dict(action.payload)
        out["action_id"] = action.id
        out["ask"] = action.ask
        return out

    def has_pending_confirmation(self) -> bool:
        return self.active_for(USER_CONFIRMATION) is not None

    def queued_count(self) -> int:
        return len(self._wait_queue)

    def submit(
        self,
        *,
        kind: str,
        payload: dict[str, Any],
        ask: str,
        requires: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """Submit an action. Activates immediately or enqueues if blocked."""
        needed = requires or frozenset({USER_CONFIRMATION})
        action = ManagedAction(
            id=str(uuid4()),
            kind=kind,
            payload=dict(payload),
            ask=ask,
            requires=frozenset(needed),
            status="queued",
        )
        self._actions[action.id] = action

        blocked_by = [
            r for r in action.requires if r in self._holders
        ]
        if blocked_by:
            self._wait_queue.append(action.id)
            position = self._wait_queue.index(action.id) + 1
            active = self.active_for(USER_CONFIRMATION)
            return {
                "ok": True,
                "queued": True,
                "proposed": False,
                "action_id": action.id,
                "queue_position": position,
                "blocked_by": blocked_by,
                "active": active.to_dict() if active else None,
                "queued_action": action.to_dict(),
                # No ask — do not speak over the active confirmation.
                "ask": None,
            }

        self._activate(action)
        self._notify_confirmation()
        return {
            "ok": True,
            "queued": False,
            "proposed": True,
            "action_id": action.id,
            "pending": dict(action.payload),
            "local_label": action.payload.get("local_label"),
            "ask": action.ask,
            "queue_remaining": len(self._wait_queue),
        }

    def revise_active(
        self,
        resource: str,
        *,
        payload: dict[str, Any],
        ask: str,
    ) -> dict[str, Any]:
        """Update the active holder of ``resource`` (correction). Queue untouched."""
        action = self.active_for(resource)
        if action is None:
            return {
                "ok": False,
                "error": f"No active action holding {resource}",
            }
        action.payload = dict(payload)
        action.ask = ask
        self._notify_confirmation()
        return {
            "ok": True,
            "proposed": True,
            "queued": False,
            "action_id": action.id,
            "pending": dict(action.payload),
            "local_label": action.payload.get("local_label"),
            "ask": action.ask,
            "queue_remaining": len(self._wait_queue),
        }

    def resolve_active(
        self,
        resource: str,
    ) -> tuple[ManagedAction | None, ManagedAction | None, dict | None]:
        """
        Mark the active holder resolved and promote the next waiter.

        Returns (resolved, next_active, error_dict).
        """
        action = self.active_for(resource)
        if action is None:
            return None, None, {
                "ok": False,
                "error": f"No active action holding {resource}",
            }
        action.status = "resolved"
        for r in action.requires:
            if self._holders.get(r) == action.id:
                del self._holders[r]

        nxt = self._promote_next()
        self._notify_confirmation()
        return action, nxt, None

    def discard_active(
        self,
        resource: str,
    ) -> tuple[ManagedAction | None, ManagedAction | None, dict | None]:
        """Discard the active holder without executing; promote next waiter."""
        action = self.active_for(resource)
        if action is None:
            return None, None, {
                "ok": False,
                "error": f"No active action holding {resource}",
            }
        action.status = "discarded"
        for r in action.requires:
            if self._holders.get(r) == action.id:
                del self._holders[r]
        nxt = self._promote_next()
        self._notify_confirmation()
        return action, nxt, None

    def _activate(self, action: ManagedAction) -> None:
        action.status = "active"
        for r in action.requires:
            self._holders[r] = action.id

    def _promote_next(self) -> ManagedAction | None:
        """Activate the first queued action whose resources are all free."""
        i = 0
        while i < len(self._wait_queue):
            action_id = self._wait_queue[i]
            action = self._actions.get(action_id)
            if action is None or action.status != "queued":
                self._wait_queue.pop(i)
                continue
            if any(r in self._holders for r in action.requires):
                i += 1
                continue
            self._wait_queue.pop(i)
            self._activate(action)
            return action
        return None

    def _notify_confirmation(self) -> None:
        if self.on_confirmation_change is None:
            return
        self.on_confirmation_change(self.pending_confirmation())
