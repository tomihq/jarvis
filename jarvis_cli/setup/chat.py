"""Chat capability setup — currently a documented no-op."""

from __future__ import annotations

from jarvis_cli.setup.capabilities import update_capability


class ChatSetup:
    """Enable Chat without inventing install theatre."""

    def run(self) -> int:
        print("✓ Chat enabled", flush=True)
        print("", flush=True)
        print("No additional configuration is required.", flush=True)
        update_capability("chat", installed=True, enabled=True)
        return 0
