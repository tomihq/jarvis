"""In-RAM conversational context for the current auth session."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from state.action_coordinator import ActionCoordinator, USER_CONFIRMATION
from state.pending_confirm_store import PendingConfirmStore


# Keep recent turns for short follow-ups (propose → yes / correction).
MAX_MESSAGES = 6
MAX_EVENTS = 8

_CANCEL_NOTICE = "Cancelled the pending proposal."


@dataclass
class SessionMemory:
    messages: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    actions: ActionCoordinator = field(default_factory=ActionCoordinator)
    # Last successful list_* / list_day scope for "list those" follow-ups.
    last_store_list: tuple[str, str | None] | None = None
    _pending_store: PendingConfirmStore | None = field(
        default=None, repr=False
    )
    _session_notice: str | None = field(default=None, repr=False)
    _history_hook: Any = field(default=None, repr=False)
    _interrupt_line: str | None = field(default=None, repr=False)

    def attach_pending_store(
        self,
        path: Path | PendingConfirmStore | None,
    ) -> None:
        """Wire durable pending_confirm.json (profile tasks dir)."""
        if path is None:
            self._pending_store = None
            return
        if isinstance(path, PendingConfirmStore):
            self._pending_store = path
        else:
            self._pending_store = PendingConfirmStore(path)
        self.actions.on_confirmation_change = self._sync_pending_store
        # Discard orphan file from a prior crash without restoring as active.
        if self._pending_store.exists() and not self.has_pending_confirmation():
            self._pending_store.clear()

    def attach_history_hook(self, hook) -> None:
        """Optional callback(role, text) for durable session search."""
        self._history_hook = hook

    # ─────────────────────────────────────────
    # Conversation
    # ─────────────────────────────────────────

    def remember_user(self, text: str) -> None:
        self.messages.append({
            "role": "user",
            "content": text,
        })
        self._trim_messages()
        if self._history_hook is not None:
            self._history_hook("user", text)

    def remember_assistant(self, text: str) -> None:
        self.messages.append({
            "role": "assistant",
            "content": text,
        })
        self._trim_messages()
        if self._history_hook is not None:
            self._history_hook("assistant", text)

    def interrupt_last_assistant(self, spoken_text: str) -> str:
        """Keep only what was spoken or shown. Stash a one-shot note.

        The note is not assistant text. Empty spoken text drops the reply.
        """
        kept = (spoken_text or "").strip()
        idx = None
        previous = ""
        for i in range(len(self.messages) - 1, -1, -1):
            if self.messages[i].get("role") == "assistant":
                idx = i
                previous = self.messages[i].get("content") or ""
                break
        if idx is not None:
            if kept:
                self.messages[idx]["content"] = kept
            else:
                del self.messages[idx]
        store = getattr(self, "_history_store", None)
        if store is not None and previous:
            store.replace_latest_content("assistant", previous, kept)
        episodes = getattr(self, "_episode_index", None)
        if episodes is not None and previous:
            try:
                episodes.revise_latest_assistant(previous, kept)
            except Exception:
                pass
        self._interrupt_line = (
            "The previous reply was interrupted after these words: "
            f"{kept or '(nothing was spoken or shown)'}. "
            "The cut is approximate. Do not resume that reply unless asked."
        )
        return kept

    def has_interrupt_line(self) -> bool:
        return self._interrupt_line is not None

    def take_interrupt_line(self) -> str | None:
        line = self._interrupt_line
        self._interrupt_line = None
        return line

    # ─────────────────────────────────────────
    # Pending confirmation (via exclusive resource)
    # ─────────────────────────────────────────

    def has_pending_confirmation(self) -> bool:
        return self.actions.has_pending_confirmation()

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

    def _sync_pending_store(
        self,
        payload: dict[str, Any] | None,
    ) -> None:
        if self._pending_store is None:
            return
        self._pending_store.save(payload)

    # ─────────────────────────────────────────
    # One-shot session notices (goodbye / idle)
    # ─────────────────────────────────────────

    def pop_session_notice(self) -> str | None:
        notice = self._session_notice
        self._session_notice = None
        return notice

    def peek_session_notice(self) -> str | None:
        return self._session_notice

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

    def remember_store_list(
        self,
        intent: str,
        local_date: str | None,
    ) -> None:
        self.last_store_list = (intent, local_date)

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
        had_pending = self.actions.has_pending_confirmation()
        self.messages.clear()
        self.events.clear()
        self.last_store_list = None
        self.actions.reset()
        if self._pending_store is not None:
            self._pending_store.clear()
        if had_pending:
            self._session_notice = _CANCEL_NOTICE

    def _trim_messages(self) -> None:
        if len(self.messages) > MAX_MESSAGES:
            self.messages = self.messages[-MAX_MESSAGES:]

    def _trim_events(self) -> None:
        if len(self.events) > MAX_EVENTS:
            self.events = self.events[-MAX_EVENTS:]
