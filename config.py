from pathlib import Path
import ollama

SAMPLE_RATE = 16000

WAKE_BLOCK_SAMPLES = 1280  # 80 ms @ 16 kHz

# Ignore wake hits while the mic/model settle after TTS / session end
# (echo of "Goodbye." and stale openWakeWord features both false-trigger).
WAKE_WARMUP_SECONDS = 1.5

# Require consecutive frames above threshold before accepting a wake.
WAKE_CONFIRM_FRAMES = 2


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

MEMORY_DIR = DATA_DIR / "memory"
TASKS_DIR = DATA_DIR / "tasks"
DEFAULT_DELAYED_JOBS_PATH = TASKS_DIR / "delayed_jobs.json"

MODEL = "llama3.1:8b"
CTX_LENGTH = 16384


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

DEFAULT_TTS_VOICE = "en_US-ryan-medium"

# Piper voice ids from https://github.com/rhasspy/piper/blob/master/VOICES.md
PIPER_VOICES = {
    "en_US-ryan-medium": "en/en_US/ryan/medium",
    "en_US-joe-medium": "en/en_US/joe/medium",
    "en_US-john-medium": "en/en_US/john/medium",
    "en_US-bryce-medium": "en/en_US/bryce/medium",
    "en_US-lessac-medium": "en/en_US/lessac/medium",
    "en_US-amy-medium": "en/en_US/amy/medium",
}

PIPER_BASE_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"
)


def piper_model_path(voice_id: str) -> Path:
    return PIPER_DIR / f"{voice_id}.onnx"


def piper_config_path(voice_id: str) -> Path:
    return PIPER_DIR / f"{voice_id}.onnx.json"


# Backward-compatible alias used elsewhere.
PIPER_MODEL = piper_model_path(DEFAULT_TTS_VOICE)


# ─────────────────────────────────────────────
# Google Calendar
# ─────────────────────────────────────────────

GOOGLE_CREDENTIALS = CONFIG_PATH.parent / "google-credentials.json"
GOOGLE_CALENDAR_TOKEN = CONFIG_PATH.parent / "google-calendar-token.json"
GOOGLE_CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


# ─────────────────────────────────────────────
# Spotify
# ─────────────────────────────────────────────

SPOTIFY_CREDENTIALS = CONFIG_PATH.parent / "spotify-credentials.json"
SPOTIFY_TOKEN_CACHE = CONFIG_PATH.parent / ".spotify-token-cache"
SPOTIFY_REDIRECT_URI = "http://127.0.0.1:8080/callback"
SPOTIFY_SCOPES = (
    "user-read-currently-playing "
    "user-read-playback-state "
    "user-modify-playback-state"
)
SPOTIFY_POLL_INTERVAL_SEC = 2.5


# ─────────────────────────────────────────────
# Google TV (Android TV Remote v2)
# ─────────────────────────────────────────────

TV_CONFIG = CONFIG_PATH.parent / "tv.json"
TV_CERT = CONFIG_PATH.parent / "tv-cert.pem"
TV_KEY = CONFIG_PATH.parent / "tv-key.pem"
TV_CLIENT_NAME = "Jarvis"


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
DEFAULT_HOME_CITY = "Buenos Aires"
DEFAULT_HOME_COUNTRY = "Argentina"
DEFAULT_TIMEZONE = "America/Argentina/Buenos_Aires"

RESPONSES = {
    "unlock": "Welcome back.",
    "lock": "Locking the computer.",
    "terminal": "Opening the terminal.",
    "firefox": "Opening Firefox.",
    "volume_up": "Turning the volume up.",
    "volume_down": "Turning the volume down.",
    "mute": "Toggling mute.",
    "spotify_pause": "Paused.",
    "spotify_resume": "Resumed.",
    "spotify_next": "Next.",
    "spotify_previous": "Previous.",
    "reset_layout": "Layout reset.",
    "help": "Here's what I can do.",
}

SCREEN_WIDTH = 1920
SCREEN_HEIGHT = 1080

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

    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    TASKS_DIR.mkdir(parents=True, exist_ok=True)