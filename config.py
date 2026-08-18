from pathlib import Path

SAMPLE_RATE = 16000

WAKE_BLOCK_SAMPLES = 1280  # 80 ms @ 16 kHz


# ─────────────────────────────────────────────
# Base paths
# ─────────────────────────────────────────────

CONFIG_PATH = (
    Path.home()
    / ".config"
    / "jarvis-assistant"
    / "config.json"
)

DATA_DIR = (
    Path.home()
    / ".local"
    / "share"
    / "jarvis-assistant"
)


# ─────────────────────────────────────────────
# Voice identity
# ─────────────────────────────────────────────

VOICE_DIR = DATA_DIR / "voice"

VOICE_SAMPLES_DIR = VOICE_DIR / "samples"

VOICE_EMBEDDINGS = VOICE_DIR / "embeddings.npy"

VOICE_PROFILE = VOICE_DIR / "profile.json"


# ─────────────────────────────────────────────
# TTS
# ─────────────────────────────────────────────

PIPER_DIR = DATA_DIR / "piper"

PIPER_MODEL = PIPER_DIR / "en_US-lessac-medium.onnx"


# ─────────────────────────────────────────────
# Voice enrollment
# ─────────────────────────────────────────────

ENROLL_PHRASES = [
    "Hey Jarvis, open Visual Studio Code.",
    "What's on my calendar today?",
    "Turn the volume down please.",
    "Good morning Jarvis, how are you?",
    "I need to remember something for tomorrow.",
    "Open the terminal.",
    "What time is my next meeting?",
    "Jarvis, I'm testing my voice recognition system.",
]


# ─────────────────────────────────────────────
# TTS responses
# ─────────────────────────────────────────────

DEFAULT_USER_NAME = "Tom"

RESPONSES = {
    "unlock": "Welcome back.",
    "lock": "Locking the computer.",
    "terminal": "Opening the terminal.",
    "vscode": "Opening Visual Studio Code.",
    "firefox": "Opening Firefox.",
    "volume_up": "Turning the volume up.",
    "volume_down": "Turning the volume down.",
    "mute": "Toggling mute.",
}

TTS_MESSAGES = {
    "greeting": "Hey {name}, what's up?",
    "follow_up": "What can I do for you?",
    "goodbye": "Goodbye.",
    "voice_rejected": "I don't recognize your voice.",
    "command_unknown": "I didn't understand that command.",
    "action_failed": "Sorry, I couldn't complete that.",
}

GREETING_PHRASES = [
    "hello jarvis",
    "hi jarvis",
    "hey jarvis",
    "good morning jarvis",
    "good afternoon jarvis",
    "good evening jarvis",
    "hello",
    "hi there",
    "how are you",
]

def ensure_dirs():
    # ~/.config/jarvis-assistant/
    CONFIG_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ~/.local/share/jarvis-assistant/
    DATA_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ~/.local/share/jarvis-assistant/voice/
    VOICE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ~/.local/share/jarvis-assistant/voice/samples/
    VOICE_SAMPLES_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    # ~/.local/share/jarvis-assistant/piper/
    PIPER_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )