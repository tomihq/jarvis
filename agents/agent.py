from datetime import datetime
import re
import time
from zoneinfo import ZoneInfo

import ollama

from computer.controller import DesktopController
from computer.fake_provider import FakeUIProvider
from computer.ollama_vision import OllamaVisionProvider
from computer.pyautogui_provider import PyAutoGUIProvider
from computer.tools import ComputerTools
from features.session.session_memory import SessionMemory
from system.tools import SystemTools
from tools.registry import weather
from tools.calendar import _get_service, _parse_datetime
from tools.web_search import web_search
from tools import spotify as spotify_api
from config import MODEL
from agents.prompt_builder import (
    build_system_prompt,
    enabled_tool_names,
    filter_tools,
)

ui_provider = PyAutoGUIProvider()
vision_provider = OllamaVisionProvider()

desktop = DesktopController(
    ui_provider=ui_provider,
    vision_provider=vision_provider,
)

computer_tools = ComputerTools(desktop)
system_tools = SystemTools()

# Final replies that claim Spotify did something — only valid after a real tool call.
_SPOTIFY_CLAIM_RE = re.compile(
    r"\b("
    r"playing|paused\.?|resumed\.?|skipped|"
    r"next\.|previous\.|"
    r"(i('m| am)|now)\s+playing|"
    r"(i('ve| have)\s+)?(paused|resumed|skipped|played)\b"
    r")",
    re.IGNORECASE,
)

_SPOTIFY_TOOLS = frozenset(
    {
        "spotify_play",
        "spotify_pause",
        "spotify_resume",
        "spotify_next",
        "spotify_previous",
        "spotify_now_playing",
    }
)

_SPOTIFY_TOOL_NUDGE = (
    "[Jarvis runtime] You claimed a Spotify result without calling a "
    "Spotify tool this turn. Call the correct tool now "
    "(spotify_play / spotify_pause / spotify_resume / spotify_next / "
    "spotify_previous / spotify_now_playing), then confirm using only "
    "that tool's result. Do not invent that a song is playing."
)

_SPOTIFY_UNGROUNDED_FALLBACK = (
    "I didn't actually change Spotify yet — I need to call the player "
    "first. Say the song again and I'll play it."
)


def _spotify_play_confirmation(result: dict) -> str:
    if result.get("error"):
        return f"Couldn't play that: {result['error']}"
    title = result.get("matched_title") or result.get("title")
    artists = result.get("matched_artists") or result.get("artists")
    if not title:
        return "Done."
    if artists:
        return f'Playing "{title}" by {artists}.'
    return f'Playing "{title}".'

def calendar_events(start: str, end: str) -> dict:
    """
    Get the user's Google Calendar events between two datetimes.

    Args:
        start: Start datetime in ISO 8601 format.
        end: End datetime in ISO 8601 format.
    """
    service = _get_service()

    time_min = _parse_datetime(start)
    time_max = _parse_datetime(end)

    if time_max <= time_min:
        raise ValueError(
            "The 'end' datetime must be after 'start'."
        )

    result = service.events().list(
        calendarId="primary",
        timeMin=time_min.isoformat(),
        timeMax=time_max.isoformat(),
        maxResults=50,
        singleEvents=True,
        orderBy="startTime",
    ).execute()

    events = result.get("items", [])

    return {
        "count": len(events),
        "events": [
            {
                "id": event.get("id"),
                "summary": event.get("summary"),
                "description": event.get("description"),
                "location": event.get("location"),
                "start": event.get("start"),
                "end": event.get("end"),
                "status": event.get("status"),
                "html_link": event.get("htmlLink"),
            }
            for event in events
        ],
    }

def computer_find(
    role: str | None = None,
    name: str | None = None,
) -> dict:

    elements = desktop.find(role=role, name=name)

    if not elements:
        return {
            "found": False,
            "elements": [],
            "next_action": "Use computer_locate for visual search.",
        }

    return {
        "found": True,
        "elements": [element.to_dict() for element in elements],
    }


def computer_click(element_id: str) -> str:
    """
    Click a UI element by its ID.

    Args:
        element_id: ID returned by computer_find.
    """
    return computer_tools.click(element_id)


def computer_type(element_id: str, text: str) -> str:
    """
    Type text into a UI element by its ID.

    Args:
        element_id: ID returned by computer_find.
        text: Text to type.
    """
    return computer_tools.type(element_id, text)


def computer_press(key: str) -> str:
    """
    Press a keyboard key.

    Args:
        key: Key to press, such as ENTER, ESC, TAB, or SPACE.
    """
    return computer_tools.press(key)

def computer_scroll(direction: str, amount: int) -> str:
    """
    Scroll the current computer interface.

    Args:
        amount: Positive values scroll up, negative values scroll down.
    """
    return computer_tools.scroll(direction, amount)


def computer_hotkey(keys: str) -> str:
    """
    Press multiple keyboard keys simultaneously.

    Args:
        keys: Keys to press together, such as "CTRL+C".
    """
    key_list = [
        key.strip()
        for key in keys.replace("+", " ").split()
        if key.strip()
    ]

    return computer_tools.hotkey(*key_list)

def computer_locate(prompt: str) -> dict:
    return desktop.locate(prompt)

def computer_click_at(x: int, y: int) -> str:
    return computer_tools.click_at(x, y)

def computer_click_visual(prompt: str) -> str:
    result = desktop.locate(prompt)

    if not result.get("found"):
        return f"Could not find '{prompt}'."

    x = result["x"]
    y = result["y"]

    desktop.click_at(x, y)

    return f"Clicked '{result.get('description', prompt)}' at ({x}, {y})."

def computer_type_focused(text: str) -> str:
    desktop.type_focused(text)
    return f"Typed '{text}' into the currently focused element."


def spotify_now_playing() -> dict:
    """
    Get what is currently playing on Spotify.

    Use when the user asks what song is playing, the current track,
    or Spotify playback status.
    """
    return spotify_api.publish_playback(spotify_api.get_now_playing())


def spotify_pause() -> dict:
    """
    Pause Spotify playback.

    Use when the user asks to pause the song, pause Spotify, or stop
    the music temporarily. The UI updates automatically — return only
    a short status, not track metadata.
    """
    spotify_api.pause()
    return {"ok": True, "action": "paused"}


def spotify_resume() -> dict:
    """
    Resume / unpause the current Spotify playback (same track as before).

    Use for: "play the music", "play music", "resume", "unpause",
    "continue", "keep playing", "start playing again" — when the user
    wants Spotify to play again WITHOUT choosing a new song.

    Do NOT use this when the user names a specific song or artist.
    The UI updates automatically — return only a short status.
    """
    spotify_api.resume()
    return {"ok": True, "action": "resumed"}


def spotify_next() -> dict:
    """
    Skip to the next Spotify track.

    Use when the user asks for the next song or to skip the current track.
    The UI updates automatically — return only a short status, not track
    metadata.
    """
    spotify_api.next_track()
    return {"ok": True, "action": "next"}


def spotify_previous() -> dict:
    """
    Go to the previous Spotify track.

    Use when the user asks for the previous song or to go back a track.
    The UI updates automatically — return only a short status, not track
    metadata.
    """
    spotify_api.previous_track()
    return {"ok": True, "action": "previous"}


def spotify_play(query: str) -> dict:
    """
    Search Spotify for a specific song/artist and play the best match.

    Use ONLY when the user names what to play, e.g. "play Instant Crush",
    "put on AC/DC", "play something by Daft Punk".

    Do NOT use for generic resume requests like "play the music",
    "play music", "resume", or "unpause" — use spotify_resume instead.

    Args:
        query: Song and/or artist name to search for (never a vague word
            like just "music" unless they literally want that title).
    """
    return spotify_api.play_search(query)


def system_info() -> dict:
    """
    Get basic information about the host operating system.

    Use at the start of OS tasks (especially opening applications) so you
    know whether this machine is Linux and which distribution it runs.
    """
    return system_tools.system_info()


def execute_readonly(command: str) -> dict:
    """
    Run an inspection-only command to discover how the host is set up.

    Use to find applications and launch paths (e.g. "which brave-browser",
    "flatpak list", "ls /usr/share/applications"). Does not modify the
    system. Destructive or write commands are rejected.

    Args:
        command: A single inspection command as a string (no shell pipes).
    """
    return system_tools.execute_readonly(command)


def execute(command: str) -> dict:
    """
    Launch an application or host action discovered via research.

    V1 is for starting apps (e.g. "brave-browser", "/usr/bin/firefox",
    "flatpak run com.spotify.Client"). Not for installs, file changes,
    or free-form shell scripts.

    On X11, after launch the host raises the new window on the primary
    monitor (keeps size; does not force fullscreen).

    Args:
        command: Launch argv as a single string (no shell pipes).
    """
    return system_tools.execute(command)


def processes(name_contains: str | None = None) -> dict:
    """
    List running processes, optionally filtered by a name substring.

    Use to verify that an app started after execute, or when the user
    asks what is running. Do NOT use this to refuse launching: if the
    user asked to open/launch/start an app, always call execute even
    when processes already show it running.

    Args:
        name_contains: Optional case-insensitive substring to filter by
            process name or command line (e.g. "spotify", "brave").
    """
    return system_tools.processes(name_contains=name_contains)


TOOLS = {
    "calendar_events": calendar_events,
    "weather": weather,
    "web_search": web_search,
    "spotify_now_playing": spotify_now_playing,
    "spotify_pause": spotify_pause,
    "spotify_resume": spotify_resume,
    "spotify_next": spotify_next,
    "spotify_previous": spotify_previous,
    "spotify_play": spotify_play,
    "system_info": system_info,
    "execute_readonly": execute_readonly,
    "execute": execute,
    "processes": processes,
    "computer_find": computer_find,
    "computer_click": computer_click,
    "computer_type": computer_type,
    "computer_press": computer_press,
    "computer_scroll": computer_scroll,
    "computer_hotkey": computer_hotkey,
    "computer_click_visual": computer_click_visual,
    "computer_type_focused": computer_type_focused,
}


TOOL_METADATA = {
    "weather": {
        "summary": "Check the weather",
        "example": "What's the weather in Buenos Aires?",
    },
    "calendar_events": {
        "summary": (
            "Get Google Calendar events within a specific time range. "
            "Use ISO 8601 datetimes for start and end."
        ),
        "example": "What do I have tomorrow?",
    },
    "web_search": {
        "summary": "Search the internet",
        "example": "What's Emma Stone doing lately?",
    },
    "system_info": {
        "summary": "Get the host OS / distribution info",
        "example": "What operating system is this?",
    },
    "execute_readonly": {
        "summary": "Inspect the system with a readonly command",
        "example": "which brave-browser",
    },
    "execute": {
        "summary": "Launch an application on the host",
        "example": "Open Brave",
    },
    "processes": {
        "summary": "List or filter running processes (verify after launch)",
        "example": "Did Brave start?",
    },
    "spotify_now_playing": {
        "summary": "Show the current Spotify track",
        "example": "What song is playing?",
    },
    "spotify_pause": {
        "summary": "Pause Spotify",
        "example": "Please pause the song",
    },
    "spotify_resume": {
        "summary": "Resume the current Spotify track (unpause)",
        "example": "Play the music",
    },
    "spotify_next": {
        "summary": "Skip to the next Spotify track",
        "example": "Next song",
    },
    "spotify_previous": {
        "summary": "Go to the previous Spotify track",
        "example": "Previous song",
    },
    "spotify_play": {
        "summary": "Search Spotify and play a named track/artist",
        "example": "Play Instant Crush by Daft Punk",
    },
    "computer_find": {
        "summary": "Find an element in the current desktop interface.",
        "example": "Find the Spotify search box.",
    },
    "computer_click": {
        "summary": "Click a desktop UI element by its ID.",
        "example": "Click the Spotify Play button.",
    },
    "computer_type": {
        "summary": "Type text into a desktop UI element by its ID.",
        "example": "Type 'Daft Punk' into the Spotify search box.",
    },
    "computer_press": {
        "summary": "Press a keyboard key.",
        "example": "Press Enter.",
    },
}

class Agent:
    def __init__(self, cfg: dict, memory: SessionMemory):
        self.cfg = cfg
        self.memory = memory

    def _active_tools(self) -> dict:
        return filter_tools(TOOLS)

    def _spotify_enabled(self) -> bool:
        return bool(enabled_tool_names() & _SPOTIFY_TOOLS)

    def _system_message(self) -> dict:
        now = datetime.now().astimezone()

        return {
            "role": "system",
            "content": (
                build_system_prompt()
                + f"\nCurrent datetime: {now.isoformat()}"
                + f"\nTimezone: "
                + f"{self.cfg.get('calendar_timezone', 'America/Argentina/Buenos_Aires')}"
                + f"\nHome city: "
                + f"{self.cfg.get('home_city', 'Buenos Aires')}"
                + f"\nHome country: "
                + f"{self.cfg.get('home_country', 'Argentina')}"
            ),
        }

    @staticmethod
    def _claims_spotify_action(text: str) -> bool:
        return bool(text and _SPOTIFY_CLAIM_RE.search(text))

    def ask(self, text: str) -> str:
        self.memory.remember_user(text)
        active_tools = self._active_tools()
        spotify_enabled = self._spotify_enabled()

        messages = [
            {
                "role": "system",
                "content": (
                    self._system_message()["content"]
                    + "\n\n"
                    + self.memory.events_context()
                ),
            },
            *self.memory.history(),
        ]

        tools_used: set[str] = set()
        forced_spotify_retry = False
        last_play_result: dict | None = None

        while True:
            start = time.perf_counter()

            response = ollama.chat(
                model=MODEL,
                messages=messages,
                tools=list(active_tools.values()),
                options={"num_ctx": 8192},
                keep_alive="5m",
            )

            print(
                f"[agent:timing] inference: "
                f"{time.perf_counter() - start:.2f}s"
            )

            messages.append(response.message)

            # El modelo decidió que terminó
            if not response.message.tool_calls:
                answer = (response.message.content or "").strip()
                claimed = (
                    spotify_enabled and self._claims_spotify_action(answer)
                )
                used_spotify = bool(tools_used & _SPOTIFY_TOOLS)

                if claimed and not used_spotify and not forced_spotify_retry:
                    forced_spotify_retry = True
                    print(
                        "[agent] ungrounded Spotify claim — "
                        "forcing tool retry"
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": _SPOTIFY_TOOL_NUDGE,
                        }
                    )
                    continue

                if claimed and not used_spotify:
                    print(
                        "[agent] ungrounded Spotify claim after retry — "
                        "replacing answer"
                    )
                    answer = _SPOTIFY_UNGROUNDED_FALLBACK
                elif last_play_result is not None:
                    # Confirm from tool payload, not from model prose.
                    answer = _spotify_play_confirmation(last_play_result)

                self.memory.remember_assistant(answer)
                return answer

            # Ejecutamos TODAS las tools que pidió esta iteración
            for call in response.message.tool_calls:
                name = call.function.name
                arguments = call.function.arguments

                tool = active_tools.get(name)

                if tool is None:
                    messages.append({
                        "role": "tool",
                        "tool_name": name,
                        "content": f"Unknown tool: {name}",
                    })
                    continue

                print(
                    f"[agent:tool] "
                    f"name={name} "
                    f"args={arguments}"
                )

                try:
                    result = tool(**arguments)

                except Exception as exc:
                    print(f"[agent:tool:error] {exc}")

                    result = {
                        "error": str(exc)
                    }

                print(f"[agent:tool-result] {result}")
                tools_used.add(name)

                if name == "spotify_play" and isinstance(result, dict):
                    last_play_result = result

                detail = None
                if isinstance(result, dict):
                    detail = (
                        result.get("matched_title")
                        or result.get("title")
                        or result.get("action")
                        or result.get("error")
                    )
                    if detail is not None:
                        detail = str(detail)
                self.memory.remember_tool(name, detail=detail)

                messages.append({
                    "role": "tool",
                    "tool_name": name,
                    "content": str(result),
                })