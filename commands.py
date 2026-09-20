from agents.agent import TOOL_METADATA
from agents.prompt_builder import enabled_tool_names

COMMANDS = {
    "unlock": {
        "argv": ["loginctl", "unlock-session"],
        "summary": "Unlock the computer",
        "dangerous": True
    },

    "lock": {
        "argv": ["loginctl", "lock-session"],
        "summary": "Lock the computer",
        "dangerous": True
    },

    "terminal": {
        "argv": ["gnome-terminal"],
        "background": True,
        "summary": "Open the terminal",
        "dangerous": False
    },

    "firefox": {
        "argv": ["firefox"],
        "background": True,
        "summary": "Open Firefox",
        "dangerous": False
    },

    "volume_up": {
        "argv": [
            "wpctl",
            "set-volume",
            "@DEFAULT_AUDIO_SINK@",
            "5%+",
        ],
        "summary": "Turn the volume up",
        "dangerous": False
    },

    "volume_down": {
        "argv": [
            "wpctl",
            "set-volume",
            "@DEFAULT_AUDIO_SINK@",
            "5%-",
        ],
        "summary": "Turn the volume down",
        "dangerous": False
    },

    "mute": {
        "argv": [
            "wpctl",
            "set-mute",
            "@DEFAULT_AUDIO_SINK@",
            "toggle",
        ],
        "summary": "Mute or unmute audio",
        "dangerous": False
    },

    "spotify_pause": {
        "call": "spotify_pause",
        "summary": "Pause Spotify",
        "dangerous": False,
    },

    "spotify_resume": {
        "call": "spotify_resume",
        "summary": "Resume Spotify",
        "dangerous": False,
    },

    "spotify_next": {
        "call": "spotify_next",
        "summary": "Next Spotify track",
        "dangerous": False,
    },

    "spotify_previous": {
        "call": "spotify_previous",
        "summary": "Previous Spotify track",
        "dangerous": False,
    },

    "reset_layout": {
        "call": "scene_reset_layout",
        "aliases": [
            "reset the layout",
            "reset the ui",
            "put the widgets back",
        ],
        "summary": "Reset the HUD canvas to the initial layout",
        "dangerous": False,
    },

    "help": {
        "info_only": True,
        "summary": "Explain what I can do",
        "dangerous": False
    },
}


def _example_phrase(spec: dict) -> str:
    return spec["aliases"][0]


def capabilities_speech() -> str:
    allowed_tools = enabled_tool_names()

    actions = [
        spec["summary"]
        for name, spec in COMMANDS.items()
        if not spec.get("info_only")
        and (
            "call" not in spec
            or spec["call"] in allowed_tools
        )
    ]

    tools = [
        spec["summary"]
        for name, spec in TOOL_METADATA.items()
        if name in allowed_tools
    ]

    all_items = actions + tools

    if not all_items:
        return "I don't have any available capabilities."

    if len(all_items) == 1:
        joined = all_items[0]
    else:
        joined = ", ".join(all_items[:-1]) + f", and {all_items[-1]}"

    return (
        f"I can {joined.lower()}. "
        "Ask me what I can do anytime, or say goodbye when you're finished."
    )

def print_capabilities() -> None:
    print()
    print("[jarvis] Here's what I can do:")
    print()

    print("  Actions")
    print()

    for name, spec in COMMANDS.items():
        if spec.get("info_only"):
            continue

        example = _example_phrase(spec)

        print(f"  • {spec['summary']}")
        print(f'    Say: "{example}"')
        print()

    print("  Tools")
    print()

    print("  • Check the weather")
    print('    Say: "What\'s the weather in Buenos Aires?"')
    print()

    print("  • Check your Google Calendar")
    print('    Say: "What do I have tomorrow?"')
    print()

    help_spec = COMMANDS["help"]

    print(f"  • {help_spec['summary']}")
    print(f'    Say: "{_example_phrase(help_spec)}"')
    print()

    print("  • End the session")
    print('    Say: "goodbye"')
    print()