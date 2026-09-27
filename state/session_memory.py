"""In-RAM conversational context for the current auth session."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from state.action_coordinator import ActionCoordinator, USER_CONFIRMATION


# Keep recent turns for short follow-ups (propose → yes / correction).
MAX_MESSAGES = 6
MAX_EVENTS = 8


@dataclass
class SessionMemory:
    messages: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    actions: ActionCoordinator = field(default_factory=ActionCoordinator)

    # ─────────────────────────────────────────
    # Conversation
    # ─────────────────────────────────────────

    def remember_user(self, text: str) -> None:
        self.messages.append({
            "role": "user",
            "content": text,
        })
        self._trim_messages()

    def remember_assistant(self, text: str) -> None:
        self.messages.append({
            "role": "assistant",
            "content": text,
        })
        self._trim_messages()

    # ─────────────────────────────────────────
    # Pending confirmation (via exclusive resource)
    # ─────────────────────────────────────────

    @property
    def pending_confirmation(self) -> dict[str, Any] | None:
        """Active payload holding USER_CONFIRMATION (or None)."""
        return self.actions.pending_confirmation()

    def set_pending_confirmation(self, pending: dict[str, Any]) -> None:
        """Replace/revise the active confirmation payload (legacy helper)."""
        ask = pending.get("ask") or ""
        kind = pending.get("kind") or "task_with_reminder"
        if self.actions.has_pending_confirmation():
            self.actions.revise_active(
                USER_CONFIRMATION,
                payload=pending,
                ask=ask,
            )
        else:
            self.actions.submit(
                kind=kind,
                payload=pending,
                ask=ask,
            )

    def clear_pending_confirmation(self) -> None:
        """Resolve/discard without promote — prefer coordinator resolve."""
        if self.actions.has_pending_confirmation():
            self.actions.resolve_active(USER_CONFIRMATION)

    # ─────────────────────────────────────────
    # Events
    # ─────────────────────────────────────────

    def remember_event(
        self,
        event_type: str,
        name: str,
        success: bool = True,
        detail: str | None = None,
        actor: str = "system",
    ) -> None:
        self.events.append({
            "type": event_type,
            "name": name,
            "success": success,
            "detail": detail,
            "actor": actor,
            "timestamp": datetime.now().astimezone().isoformat(),
        })

        self._trim_events()

    def remember_action(
        self,
        action: str,
        success: bool,
        actor: str = "intent_router",
    ) -> None:
        self.remember_event(
            event_type="action",
            name=action,
            success=success,
            actor=actor,
        )

    def remember_tool(
        self,
        tool: str,
        detail: str | None = None,
        actor: str = "general",
    ) -> None:
        self.remember_event(
            event_type="tool",
            name=tool,
            success=True,
            detail=detail,
            actor=actor,
        )

    # ─────────────────────────────────────────
    # Read
    # ─────────────────────────────────────────

    def history(self) -> list[dict]:
        return list(self.messages)

    def recent_events(self) -> list[dict]:
        return list(self.events)

    def events_context(self) -> str:
        if not self.events:
            return "No recent session events."

        lines = ["Recent session events:"]

        for event in self.events:
            line = (
                f"- {event['type']}: {event['name']} "
                f"(success={event['success']}"
                f", actor={event.get('actor', 'unknown')})"
            )

            if event.get("detail"):
                line += f" — {event['detail']}"

            lines.append(line)

        return "\n".join(lines)

    # ─────────────────────────────────────────
    # Lifecycle
    # ─────────────────────────────────────────

    def reset(self) -> None:
        self.messages.clear()
        self.events.clear()
        self.actions.reset()

    def _trim_messages(self) -> None:
        if len(self.messages) > MAX_MESSAGES:
            self.messages = self.messages[-MAX_MESSAGES:]

    def _trim_events(self) -> None:
        if len(self.events) > MAX_EVENTS:
            self.events = self.events[-MAX_EVENTS:]
