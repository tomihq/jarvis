"""Compose per-turn agent context: only the packs this utterance needs.

Machine-level `enabled()` still gates integrations (Spotify configured, etc.).
Utterance selection further drops heavy packs so Ollama does not receive
every tool schema + prompt file on every turn.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Always available on the conversational path (small schemas / prompts).
#
# Keep this set stable across ordinary turns: with the derived coordinator
# model the tool schemas sit at the head of the KV-cached prefix, so a
# constant core set costs ~0 prefill per turn, whereas changing the set
# between turns forces a cache swap (~1s) or a full re-evaluation (~5s).
# Do not add a "fewer tools for chit-chat" shortcut here — measured slower,
# and it removes capabilities the user cannot see.
CORE_PACK_IDS: frozenset[str] = frozenset(
    {
        "memory",
        "tasks",
        "weather",
        "web_search",
        "specialists",
        "plans",
    }
)

# Heavy / domain packs: included only when the utterance (or recent
# session tool use) suggests them. Substrings are casefold-matched.
#
# Search and page reading stay in the core web pack: answering a
# question must not wait for the user to name a tool. The visible
# browser and Twitch are means, loaded only when this turn is about
# looking at a page or watching someone. "open" / "abrí" load both
# the app launcher and the browser so the model can choose a window
# versus an installed application without a catalog of sites.
PACK_TRIGGERS: dict[str, tuple[str, ...]] = {
    "system": (
        "open ",
        "open\t",
        "launch",
        "start ",
        "abrí",
        "abri ",
        "abre ",
        "abrir",
        "ejecut",
        "flatpak",
        "which ",
        "application",
        "aplicación",
        "aplicacion",
        "process",
        "proceso",
        "system info",
        "sistema operativo",
        "what os",
    ),
    "computer": (
        "click",
        "clic",
        "screen",
        "pantalla",
        "type ",
        "escrib",
        "scroll",
        "hotkey",
        "shortcut",
        "atalho",
        "desktop",
        "mouse",
        "cursor",
        "inspect",
        "look at",
        "mirá",
        "mira ",
        "what am i looking",
        "qué estoy viendo",
        "que estoy viendo",
        "ui ",
        "button",
        "botón",
        "boton",
    ),
    "spotify": (
        "spotify",
        "song",
        "music",
        "música",
        "musica",
        "canción",
        "cancion",
        "playlist",
        "pause",
        "pausá",
        "pausa",
        "resume",
        "skip",
        "next track",
        "previous track",
        "siguiente canción",
        "play ",
        "poné ",
        "pone ",
        "reproduc",
    ),
    "tv": (
        " tv",
        "tv ",
        "television",
        "televisor",
        "tele ",
        "stremio",
        "netflix",
        "google tv",
        "android tv",
    ),
    "scene": (
        "hud",
        "scene",
        "widget",
        "canvas",
        "layout",
        "reset the layout",
        "reset layout",
    ),
    "calendar": (
        "calendar",
        "calendario",
        "agenda",
        "meeting",
        "reunión",
        "reunion",
        "schedule",
        "evento",
        "events",
        "what do i have",
        "qué tengo",
        "que tengo",
    ),
    "browser": (
        "browser",
        "navegador",
        "brave",
        "firefox",
        "chrome",
        "chromium",
        "página",
        "pagina",
        "website",
        "sitio web",
        "open ",
        "open\t",
        "launch",
        "start ",
        "abrí",
        "abri ",
        "abre ",
        "abrir",
        "andá a",
        "anda a",
        "go to ",
        "llevame",
    ),
    "twitch": (
        "twitch",
        "streamer",
        "stream",
        "en vivo",
        "en directo",
    ),
}


@dataclass(frozen=True)
class ToolPromptPack:
    """Rules + tool names for one optional integration."""

    id: str
    tools: tuple[str, ...]
    prompt_file: str | None
    enabled: Callable[[], bool]


def _spotify_enabled() -> bool:
    import config as cfg
    from tools import spotify as spotify_api

    return spotify_api.is_configured() and cfg.SPOTIFY_TOKEN_CACHE.exists()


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
        id="browser",
        tools=(
            "browser_open",
            "browser_use",
        ),
        prompt_file="tools/browser.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="twitch",
        tools=("twitch_watch",),
        prompt_file="tools/twitch.txt",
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
        tools=("web_search", "web_fetch"),
        prompt_file="tools/research.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="specialists",
        tools=(
            "ask_specialist",
            "run_job",
        ),
        prompt_file="tools/specialists.txt",
        enabled=lambda: True,
    ),
    ToolPromptPack(
        id="plans",
        tools=(
            "plan_create",
            "plan_list",
            "plan_add_task",
        ),
        prompt_file="tools/plans.txt",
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
            "understanding_note",
            "memory_list",
            "memory_recall",
            "memory_replace",
            "memory_remove",
            "session_search",
            "session_browse",
        ),
        prompt_file="tools/memory.md",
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
            "tasks_cancel",
            "get_current_datetime",
            "tasks_propose_deadline",
            "reminders_propose",
            "tasks_revise_pending",
            "tasks_confirm_pending",
            "tasks_discard_pending",
            "reminders_list",
            "reminders_cancel",
            "tasks_reschedule_reminder",
            "reminders_reschedule",
        ),
        prompt_file="tools/tasks.md",
        enabled=lambda: True,
    ),
)


def _tool_to_pack() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for pack in TOOL_PROMPT_PACKS:
        for tool in pack.tools:
            mapping[tool] = pack.id
    return mapping


def _read_prompt(relative: str) -> str:
    return (PROMPTS_DIR / relative).read_text(encoding="utf-8").strip()


def machine_enabled_packs() -> list[ToolPromptPack]:
    """Packs whose integration is available on this host."""
    return [pack for pack in TOOL_PROMPT_PACKS if pack.enabled()]


def enabled_packs() -> list[ToolPromptPack]:
    """Backward-compatible alias: all machine-enabled packs (no utterance filter)."""
    return machine_enabled_packs()


def pack_ids_from_triggers(text: str) -> set[str]:
    """Gated pack ids whose trigger substrings appear in the utterance."""
    hay = f" {text.casefold()} "
    hit: set[str] = set()
    for pack_id, triggers in PACK_TRIGGERS.items():
        for trig in triggers:
            if trig.casefold() in hay:
                hit.add(pack_id)
                break
    return hit


def pack_ids_from_session_events(
    events: Iterable[dict] | None,
) -> set[str]:
    """Keep packs warm if a recent session tool belonged to them."""
    if not events:
        return set()
    mapping = _tool_to_pack()
    hit: set[str] = set()
    for event in events:
        if event.get("type") != "tool":
            continue
        name = event.get("name")
        pack_id = mapping.get(name) if isinstance(name, str) else None
        if pack_id:
            hit.add(pack_id)
    return hit


def pack_ids_from_session_messages(
    messages: Iterable[dict] | None,
) -> set[str]:
    """Keep gated packs warm from recent user turns (follow-ups)."""
    if not messages:
        return set()
    hit: set[str] = set()
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            hit |= pack_ids_from_triggers(content)
    return hit


def select_pack_ids(
    utterance: str,
    *,
    session_events: Iterable[dict] | None = None,
    session_messages: Iterable[dict] | None = None,
) -> set[str]:
    """Core + trigger hits + recent session packs, intersected with machine enablement."""
    machine = {p.id for p in machine_enabled_packs()}
    selected = set(CORE_PACK_IDS)
    selected |= pack_ids_from_triggers(utterance)
    selected |= pack_ids_from_session_events(session_events)
    selected |= pack_ids_from_session_messages(session_messages)
    return selected & machine


def packs_for_ids(pack_ids: set[str]) -> list[ToolPromptPack]:
    return [
        pack
        for pack in TOOL_PROMPT_PACKS
        if pack.id in pack_ids and pack.enabled()
    ]


def enabled_tool_names(pack_ids: set[str] | None = None) -> set[str]:
    packs = (
        packs_for_ids(pack_ids)
        if pack_ids is not None
        else machine_enabled_packs()
    )
    names: set[str] = set()
    for pack in packs:
        names.update(pack.tools)
    return names


def _personality_text() -> str:
    """Prefer the active profile's personality.md; else bundled seed."""
    try:
        from config import PERSONALITY_PATH

        if PERSONALITY_PATH.exists():
            text = PERSONALITY_PATH.read_text(encoding="utf-8").strip()
            if text:
                return text
    except Exception:
        pass
    return _read_prompt("personality.txt")


def build_system_prompt(pack_ids: set[str] | None = None) -> str:
    """Core + personality + prompt files for the selected packs."""
    packs = (
        packs_for_ids(pack_ids)
        if pack_ids is not None
        else machine_enabled_packs()
    )
    parts = [
        _read_prompt("system.txt"),
        _personality_text(),
    ]
    for pack in packs:
        if pack.prompt_file:
            parts.append(_read_prompt(pack.prompt_file))
    return "\n\n".join(parts)


def filter_tools(
    all_tools: dict,
    pack_ids: set[str] | None = None,
) -> dict:
    """Return only tools whose pack is selected (and machine-enabled)."""
    allowed = enabled_tool_names(pack_ids)
    return {name: fn for name, fn in all_tools.items() if name in allowed}


@dataclass(frozen=True)
class TurnContextBundle:
    """What one agent turn should send to the model."""

    pack_ids: frozenset[str]
    system_prompt: str
    tool_names: frozenset[str]

    def filter_tools(self, all_tools: dict) -> dict:
        return {
            name: fn
            for name, fn in all_tools.items()
            if name in self.tool_names
        }


class ContextBuilder:
    """Build a lean system prompt + tool allowlist for one utterance."""

    def build(
        self,
        utterance: str,
        *,
        session_events: Iterable[dict] | None = None,
        session_messages: Iterable[dict] | None = None,
    ) -> TurnContextBundle:
        pack_ids = select_pack_ids(
            utterance,
            session_events=session_events,
            session_messages=session_messages,
        )
        return TurnContextBundle(
            pack_ids=frozenset(pack_ids),
            system_prompt=build_system_prompt(pack_ids),
            tool_names=frozenset(enabled_tool_names(pack_ids)),
        )
