"""Jarvis paths and defaults — all profile-scoped paths come from apply_profile()."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import ollama

from jarvis_profile import (
    DEFAULT_PROFILE_ID,
    config_root,
    data_root,
    legacy_config_path,
    legacy_flat_memory_dir,
    legacy_flat_tasks_dir,
    legacy_flat_voice_dir,
    profile_config_home,
    profile_data_home,
    resolve_profile_id,
    shared_piper_dir,
    shared_speechbrain_dir,
)

SAMPLE_RATE = 16000

WAKE_BLOCK_SAMPLES = 1280  # 80 ms @ 16 kHz

# Ignore wake hits while the mic/model settle after TTS / session end
# (echo of "Goodbye." and stale openWakeWord features both false-trigger).
WAKE_WARMUP_SECONDS = 1.5

# Require consecutive frames above threshold before accepting a wake.
WAKE_CONFIRM_FRAMES = 2

MODEL = "llama3.1:8b"
# Every Ollama call that targets the coordinator model MUST send this exact
# ``num_ctx``. Ollama keys the loaded runner on context size: mixing 2048 /
# 8192 / 16384 against the same model forces a full reload (~2s) and throws
# away the KV cache on every switch, which was costing ~4-6s per user turn.
# See tests/agents/test_llm_options.py.
CTX_LENGTH = 16384
# How long Ollama keeps the coordinator model resident after the last call.
# Longer than the typical pause between spoken turns so the weights (and the
# cached prompt prefix) are still there when the user speaks again.
MODEL_KEEP_ALIVE = "30m"

# Product placeholder — never a real person's name.
DEFAULT_USER_NAME = "friend"
# Seed defaults for first-run onboard only (not product identity).
DEFAULT_HOME_CITY = "Buenos Aires"
DEFAULT_HOME_COUNTRY = "Argentina"
DEFAULT_TIMEZONE = "America/Argentina/Buenos_Aires"

# British English clone of the film voice (jgkawell/jarvis, Piper).
# Medium matches the old voice's latency. High is the same speaker, much slower.
DEFAULT_TTS_VOICE = "en_GB-jarvis-medium"

# Piper voice ids from https://github.com/rhasspy/piper/blob/master/VOICES.md
# Values are the path under PIPER_BASE_URL. Custom URLs live in PIPER_VOICE_URLS.
PIPER_VOICES = {
    "en_GB-jarvis-medium": "en/en_GB/jarvis/medium",
    "en_US-ryan-medium": "en/en_US/ryan/medium",
    "en_US-joe-medium": "en/en_US/joe/medium",
    "en_US-john-medium": "en/en_US/john/medium",
    "en_US-bryce-medium": "en/en_US/bryce/medium",
    "en_US-lessac-medium": "en/en_US/lessac/medium",
    "en_US-amy-medium": "en/en_US/amy/medium",
}

# Remote stem when the published filename is not "<voice_id>".
PIPER_VOICE_URLS = {
    "en_GB-jarvis-medium": (
        "https://huggingface.co/jgkawell/jarvis/resolve/main/"
        "en/en_GB/jarvis/medium/jarvis-medium"
    ),
}

PIPER_BASE_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"
)

GOOGLE_CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

SPOTIFY_REDIRECT_URI = "http://127.0.0.1:8080/callback"
SPOTIFY_SCOPES = (
    "user-read-currently-playing "
    "user-read-playback-state "
    "user-modify-playback-state"
)
SPOTIFY_POLL_INTERVAL_SEC = 2.5

TV_CLIENT_NAME = "Jarvis"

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

# ─────────────────────────────────────────────
# Profile-scoped paths (mutated by apply_profile)
# ─────────────────────────────────────────────

PROFILE_ID: str = DEFAULT_PROFILE_ID
ASSISTANT_DATA_ROOT: Path = Path()
ASSISTANT_CONFIG_ROOT: Path = Path()
DATA_DIR: Path = Path()
CONFIG_DIR: Path = Path()
CONFIG_PATH: Path = Path()
SECRETS_PATH: Path = Path()
PERSONALITY_PATH: Path = Path()
MEMORY_DIR: Path = Path()
TASKS_DIR: Path = Path()
SESSIONS_DIR: Path = Path()
DEFAULT_DELAYED_JOBS_PATH: Path = Path()
VOICE_DIR: Path = Path()
VOICE_SAMPLES_DIR: Path = Path()
VOICE_EMBEDDINGS: Path = Path()
VOICE_PROFILE: Path = Path()
PIPER_DIR: Path = Path()
SPEECHBRAIN_DIR: Path = Path()
PIPER_MODEL: Path = Path()
GOOGLE_CREDENTIALS: Path = Path()
GOOGLE_CALENDAR_TOKEN: Path = Path()
SPOTIFY_CREDENTIALS: Path = Path()
SPOTIFY_TOKEN_CACHE: Path = Path()
TV_CONFIG: Path = Path()
TV_CERT: Path = Path()
TV_KEY: Path = Path()


def default_models_config() -> dict:
    """Schema for coordinator + specialists (all Ollama until the owner configures otherwise)."""
    return {
        "coordinator": {"provider": "ollama", "model": MODEL},
        "specialists": {
            "code": {"provider": "ollama", "model": MODEL},
            "research": {"provider": "ollama", "model": MODEL},
            "write": {"provider": "ollama", "model": MODEL},
        },
    }


def default_capabilities_config() -> dict:
    """Symmetric capability schema (Chat may have no optional deps today)."""
    return {
        "chat": {"installed": False, "enabled": False},
        "voice": {"installed": False, "enabled": False},
    }


def default_config() -> dict:
    """Seed config for a new profile (onboard / first write)."""
    return {
        "wake_threshold": 0.50,
        "command_seconds": 20.0,
        "cooldown_seconds": 1.0,
        "language": "auto",
        "whisper_model": "medium",
        "endpointing_enabled": True,
        "soft_silence_seconds": 0.9,
        "hard_silence_seconds": 2.2,
        "speaker_verification": True,
        "speaker_threshold": 0.45,
        "user_name": DEFAULT_USER_NAME,
        "tts_enabled": True,
        "tts_voice": DEFAULT_TTS_VOICE,
        "home_city": DEFAULT_HOME_CITY,
        "home_country": DEFAULT_HOME_COUNTRY,
        "calendar_timezone": DEFAULT_TIMEZONE,
        "models": default_models_config(),
        "capabilities": default_capabilities_config(),
    }


def piper_model_path(voice_id: str) -> Path:
    return PIPER_DIR / f"{voice_id}.onnx"


def piper_config_path(voice_id: str) -> Path:
    return PIPER_DIR / f"{voice_id}.onnx.json"


def _migrate_legacy_default_profile(profile_id: str, profile_home: Path) -> None:
    """Move flat pre-profile dirs into profiles/default when needed."""
    if profile_id != DEFAULT_PROFILE_ID:
        return
    if profile_home.exists():
        return
    legacy_voice = legacy_flat_voice_dir()
    if not legacy_voice.exists():
        return

    profile_home.mkdir(parents=True, exist_ok=True)
    for name, legacy in (
        ("voice", legacy_voice),
        ("memory", legacy_flat_memory_dir()),
        ("tasks", legacy_flat_tasks_dir()),
    ):
        dest = profile_home / name
        if dest.exists() or not legacy.exists():
            continue
        try:
            legacy.rename(dest)
        except OSError:
            try:
                dest.symlink_to(legacy, target_is_directory=True)
            except OSError:
                shutil.copytree(legacy, dest)

    legacy_cfg = legacy_config_path()
    new_cfg = profile_home / "config.json"
    if legacy_cfg.exists() and not new_cfg.exists():
        try:
            shutil.copy2(legacy_cfg, new_cfg)
        except OSError:
            pass

    # OAuth files: prefer profiles/default; symlink from legacy flat config root.
    oauth_home = profile_config_home(profile_id)
    oauth_home.mkdir(parents=True, exist_ok=True)
    for fname in (
        "google-credentials.json",
        "google-calendar-token.json",
        "spotify-credentials.json",
        ".spotify-token-cache",
        "tv.json",
        "tv-cert.pem",
        "tv-key.pem",
    ):
        legacy = config_root() / fname
        dest = oauth_home / fname
        if dest.exists() or not legacy.exists():
            continue
        try:
            dest.symlink_to(legacy)
        except OSError:
            try:
                shutil.copy2(legacy, dest)
            except OSError:
                pass


def apply_profile(profile_id: str | None = None) -> str:
    """Set all path globals for ``profile_id`` (or JARVIS_PROFILE / default).

    Safe to call repeatedly (tests, ``--profile``). Honors
    ``JARVIS_DATA_ROOT`` / ``JARVIS_CONFIG_ROOT``.
    """
    global PROFILE_ID
    global ASSISTANT_DATA_ROOT, ASSISTANT_CONFIG_ROOT
    global DATA_DIR, CONFIG_DIR, CONFIG_PATH, SECRETS_PATH, PERSONALITY_PATH
    global MEMORY_DIR, TASKS_DIR, SESSIONS_DIR
    global DEFAULT_DELAYED_JOBS_PATH
    global VOICE_DIR, VOICE_SAMPLES_DIR, VOICE_EMBEDDINGS, VOICE_PROFILE
    global PIPER_DIR, SPEECHBRAIN_DIR, PIPER_MODEL
    global GOOGLE_CREDENTIALS, GOOGLE_CALENDAR_TOKEN
    global SPOTIFY_CREDENTIALS, SPOTIFY_TOKEN_CACHE
    global TV_CONFIG, TV_CERT, TV_KEY

    pid = resolve_profile_id(profile_id)
    if profile_id is not None:
        os.environ["JARVIS_PROFILE"] = pid

    ASSISTANT_DATA_ROOT = data_root()
    ASSISTANT_CONFIG_ROOT = config_root()
    PROFILE_ID = pid

    profile_home = profile_data_home(pid)
    _migrate_legacy_default_profile(pid, profile_home)

    DATA_DIR = profile_home
    CONFIG_DIR = profile_config_home(pid)
    CONFIG_PATH = DATA_DIR / "config.json"
    SECRETS_PATH = DATA_DIR / "secrets.env"
    PERSONALITY_PATH = DATA_DIR / "personality.md"
    MEMORY_DIR = DATA_DIR / "memory"
    TASKS_DIR = DATA_DIR / "tasks"
    SESSIONS_DIR = DATA_DIR / "sessions"
    DEFAULT_DELAYED_JOBS_PATH = TASKS_DIR / "delayed_jobs.json"

    VOICE_DIR = DATA_DIR / "voice"
    VOICE_SAMPLES_DIR = VOICE_DIR / "samples"
    VOICE_EMBEDDINGS = VOICE_DIR / "embeddings.npy"
    VOICE_PROFILE = VOICE_DIR / "profile.json"

    PIPER_DIR = shared_piper_dir()
    SPEECHBRAIN_DIR = shared_speechbrain_dir()
    PIPER_MODEL = piper_model_path(DEFAULT_TTS_VOICE)

    GOOGLE_CREDENTIALS = CONFIG_DIR / "google-credentials.json"
    GOOGLE_CALENDAR_TOKEN = CONFIG_DIR / "google-calendar-token.json"
    SPOTIFY_CREDENTIALS = CONFIG_DIR / "spotify-credentials.json"
    SPOTIFY_TOKEN_CACHE = CONFIG_DIR / ".spotify-token-cache"
    TV_CONFIG = CONFIG_DIR / "tv.json"
    TV_CERT = CONFIG_DIR / "tv-cert.pem"
    TV_KEY = CONFIG_DIR / "tv-key.pem"

    return PROFILE_ID


def reload_profile(profile_id: str | None = None) -> str:
    """Alias for apply_profile (tests / CLI)."""
    return apply_profile(profile_id)


def _bundled_personality_seed() -> str:
    seed = Path(__file__).resolve().parent / "prompts" / "personality.txt"
    if seed.exists():
        return seed.read_text(encoding="utf-8")
    return (
        "PERSONALITY\n\n"
        "You are Jarvis, a dry, loyal copilot.\n"
        "- Answer first. Be brief enough to be spoken aloud.\n"
        "- If they are joking, show you noticed — once. Do not perform it.\n"
        "- One specific objection when it is earned, then stop.\n"
    )


def ensure_dirs() -> None:
    """Create the active profile tree and shared model caches."""
    ASSISTANT_DATA_ROOT.mkdir(parents=True, exist_ok=True)
    ASSISTANT_CONFIG_ROOT.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    VOICE_SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    PIPER_DIR.mkdir(parents=True, exist_ok=True)
    SPEECHBRAIN_DIR.mkdir(parents=True, exist_ok=True)

    if not SECRETS_PATH.exists():
        SECRETS_PATH.write_text("", encoding="utf-8")
        try:
            SECRETS_PATH.chmod(0o600)
        except OSError:
            pass

    if not PERSONALITY_PATH.exists():
        PERSONALITY_PATH.write_text(_bundled_personality_seed(), encoding="utf-8")


# Resolve active profile at import (JARVIS_PROFILE / defaults).
apply_profile()
