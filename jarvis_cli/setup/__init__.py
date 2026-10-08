"""Composable capability setup (Chat / Voice)."""

from __future__ import annotations

from jarvis_cli.setup.capabilities import (
    CapabilityState,
    chat_enabled,
    chat_installed,
    ensure_capabilities,
    load_capabilities,
    save_capabilities,
    voice_enabled,
    voice_installed,
)
from jarvis_cli.setup.chat import ChatSetup
from jarvis_cli.setup.voice import VoiceSetup

__all__ = [
    "CapabilityState",
    "ChatSetup",
    "VoiceSetup",
    "chat_enabled",
    "chat_installed",
    "ensure_capabilities",
    "load_capabilities",
    "save_capabilities",
    "voice_enabled",
    "voice_installed",
]
