"""Compose the agent system prompt from enabled tool packs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


@dataclass(frozen=True)
class ToolPromptPack:
    """Rules + tool names for one optional integration."""

    id: str
    tools: tuple[str, ...]
    prompt_file: str | None
    enabled: Callable[[], bool]


def _spotify_enabled() -> bool:
    from tools import spotify as spotify_api
    from config import SPOTIFY_TOKEN_CACHE

    return spotify_api.is_configured() and SPOTIFY_TOKEN_CACHE.exists()


def _tv_enabled() -> bool:
    from tools import tv as tv_api

    return tv_api.is_configured()


def _calendar_enabled() -> bool:
    from tools import calendar as calendar_api

    return calendar_api.is_configured()


TOOL_PROMPT_PACKS: tuple[ToolPromptPack, ...] = (
    ToolPromptPack(
        id="system",
        tools=(
            "system_info",
            "execute_readonly",
            "execute",
            "processes",
        ),
        prompt_file="tools/system.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="computer",
        tools=(
            "computer_find",
            "computer_click",
            "computer_type",
            "computer_press",
            "computer_scroll",
            "computer_hotkey",
            "computer_click_visual",
            "computer_type_focused",
            "computer_inspect",
            # locate / click_at are used via other tools; keep rules even so.
        ),
        prompt_file="tools/computer.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="spotify",
        tools=(
            "spotify_now_playing",
            "spotify_pause",
            "spotify_resume",
            "spotify_next",
            "spotify_previous",
            "spotify_play",
        ),
        prompt_file="tools/spotify.txt",
        enabled=_spotify_enabled,
    ),
    ToolPromptPack(
        id="tv",
        tools=(
            "tv_launch_app",
            "tv_home",
            "tv_back",
            "tv_power",
            "tv_status",
            "tv_stremio_play",
        ),
        prompt_file="tools/tv.txt",
        enabled=_tv_enabled,
    ),
    ToolPromptPack(
        id="calendar",
        tools=("calendar_events",),
        prompt_file=None,
        enabled=_calendar_enabled,
    ),
    ToolPromptPack(
        id="weather",
        tools=("weather",),
        prompt_file=None,
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="web_search",
        tools=("web_search",),
        prompt_file=None,
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="scene",
        tools=(
            "scene_spawn",
            "scene_remove",
            "scene_update",
            "scene_reset_layout",
        ),
        prompt_file="tools/scene.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="memory",
        tools=(
            "memory_remember",
            "memory_list",
            "memory_recall",
        ),
        prompt_file="tools/memory.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="tasks",
        tools=(
            "tasks_create",
            "tasks_create_many",
            "tasks_list",
            "tasks_resolve",
            "tasks_complete",
            "current_time",
        ),
        prompt_file="tools/tasks.txt",
        enabled=lambda: True,
    ),
)


def _read_prompt(relative: str) -> str:
    return (PROMPTS_DIR / relative).read_text(encoding="utf-8").strip()


def enabled_packs() -> list[ToolPromptPack]:
    return [pack for pack in TOOL_PROMPT_PACKS if pack.enabled()]


def enabled_tool_names() -> set[str]:
    names: set[str] = set()
    for pack in enabled_packs():
        names.update(pack.tools)
    return names


def build_system_prompt() -> str:
    """Core + personality + prompt files for every enabled pack."""
    parts = [
        _read_prompt("system.txt"),
        _read_prompt("personality.txt"),
    ]
    for pack in enabled_packs():
        if pack.prompt_file:
            parts.append(_read_prompt(pack.prompt_file))
    return "\n\n".join(parts)


def filter_tools(all_tools: dict) -> dict:
    """Return only tools whose pack is enabled."""
    allowed = enabled_tool_names()
    return {name: fn for name, fn in all_tools.items() if name in allowed}
