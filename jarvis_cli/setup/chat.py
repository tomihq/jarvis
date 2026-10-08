"""Chat capability setup — currently a documented no-op."""

from __future__ import annotations

from jarvis_cli.setup import events
from jarvis_cli.setup.capabilities import update_capability


class ChatSetup:
    """Enable Chat without inventing install theatre."""

    def run(self) -> int:
        events.phase_started("chat", "Chat")
        events.progress("chat", 0.5, "Enabling Chat…")
        update_capability("chat", installed=True, enabled=True)
        events.progress("chat", 1.0)
        events.phase_completed("chat")
        events.log("Chat enabled — no additional configuration required", level="info")
        events.human("✓ Chat enabled")
        events.human("")
        events.human("No additional configuration is required.")
        events.done(True, "Chat enabled")
        return 0
