from agents.agent import TOOL_METADATA, TOOLS


COMMANDS = {
    "unlock": {
        "aliases": [
            "unlock", "unlock computer", "unlock my computer", "unlock the computer",
            "unluck", "unluck my computer", "unlocked my computer",
        ],
        "argv": ["loginctl", "unlock-session"],
        "summary": "Unlock the computer",
    },
    "lock": {
        "aliases": ["lock", "lock computer", "lock my computer", "lock the computer"],
        "argv": ["loginctl", "lock-session"],
        "summary": "Lock the computer",
    },
    "terminal": {
        "aliases": ["open terminal", "open the terminal", "launch terminal", "terminal"],
        "argv": ["gnome-terminal"],
        "background": True,
        "summary": "Open the terminal",
    },
    "vscode": {
        "aliases": [
            "open visual studio code", "open vs code", "open vscode", "launch visual studio code",
            "visual studio code", "vs code",
        ],
        "argv": ["code"],
        "background": True,
        "summary": "Open Visual Studio Code",
    },
    "firefox": {
        "aliases": ["open firefox", "launch firefox", "firefox"],
        "argv": ["firefox"],
        "background": True,
        "summary": "Open Firefox",
    },
    "volume_up": {
        "aliases": ["volume up", "turn the volume up", "increase volume", "raise volume"],
        "argv": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"],
        "summary": "Turn the volume up",
    },
    "volume_down": {
        "aliases": ["volume down", "turn the volume down", "decrease volume", "lower volume"],
        "argv": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
        "summary": "Turn the volume down",
    },
    "mute": {
        "aliases": ["mute", "mute audio", "mute the computer", "mute volume"],
        "argv": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
        "summary": "Mute or unmute audio",
    },
    "help": {
        "aliases": [
            "what can you do",
            "what do you know",
            "what can you do jarvis",
            "what do you know how to do",
            "help",
            "help me",
            "list commands",
            "show commands",
            "what are your commands",
            "what commands do you know",
        ],
        "info_only": True,
        "summary": "Explain what I can do",
    },
}


def _example_phrase(spec: dict) -> str:
    return spec["aliases"][0]


def capabilities_speech() -> str:
    actions = [
        spec["summary"]
        for name, spec in COMMANDS.items()
        if not spec.get("info_only")
    ]

    tools = [
        spec["summary"]
        for spec in TOOL_METADATA.values()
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