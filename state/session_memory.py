"""In-RAM conversational context for the current auth session."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


# Keep recent turns for short follow-ups (propose → yes / correction).
MAX_MESSAGES = 6
MAX_EVENTS = 8


@dataclass
class SessionMemory:
    messages: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    pending_confirmation: dict[str, Any] | None = None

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
    # Pending confirmation (structured, not chat)
    # ─────────────────────────────────────────

    def set_pending_confirmation(self, pending: dict[str, Any]) -> None:
        self.pending_confirmation = dict(pending)

    def clear_pending_confirmation(self) -> None:
        self.pending_confirmation = None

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
        self.pending_confirmation = None

    def _trim_messages(self) -> None:
        if len(self.messages) > MAX_MESSAGES:
            self.messages = self.messages[-MAX_MESSAGES:]

    def _trim_events(self) -> None:
        if len(self.events) > MAX_EVENTS:
            self.events = self.events[-MAX_EVENTS:]
