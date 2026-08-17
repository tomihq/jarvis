COMMANDS = {
    "unlock": {
        "aliases": [
            "unlock", "unlock computer", "unlock my computer", "unlock the computer",
            "unluck", "unluck my computer", "unlocked my computer",
        ],
        "argv": ["loginctl", "unlock-session"],
    },
    "lock": {
        "aliases": ["lock", "lock computer", "lock my computer", "lock the computer"],
        "argv": ["loginctl", "lock-session"],
    },
    "terminal": {
        "aliases": ["open terminal", "open the terminal", "launch terminal", "terminal"],
        "argv": ["gnome-terminal"],
        "background": True,
    },
    "vscode": {
        "aliases": [
            "open visual studio code", "open vs code", "open vscode", "launch visual studio code",
            "visual studio code", "vs code",
        ],
        "argv": ["code"],
        "background": True,
    },
    "firefox": {
        "aliases": ["open firefox", "launch firefox", "firefox"],
        "argv": ["firefox"],
        "background": True,
    },
    "volume_up": {
        "aliases": ["volume up", "turn the volume up", "increase volume", "raise volume"],
        "argv": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"],
    },
    "volume_down": {
        "aliases": ["volume down", "turn the volume down", "decrease volume", "lower volume"],
        "argv": ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"],
    },
    "mute": {
        "aliases": ["mute", "mute audio", "mute the computer", "mute volume"],
        "argv": ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
    },
}
