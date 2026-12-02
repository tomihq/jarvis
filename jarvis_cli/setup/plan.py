"""Setup capability matrix — which phases each wizard choice runs."""

from __future__ import annotations

# Choice ID → ordered setup phases (Python worker actions / Go RunSetupPhase).
SETUP_PHASES: dict[str, tuple[str, ...]] = {
    "chat": ("core", "model", "chat"),
    "voice": ("core", "model", "voice"),
    "voice+chat": ("core", "model", "chat", "voice"),
}

VOICE_ONLY_REQUIREMENT_NAMES = (
    "sounddevice",
    "faster-whisper",
    "openwakeword",
    "speechbrain",
    "piper-tts",
    "webrtcvad",
    "webrtcvad-wheels",
    "nvidia-cublas",
    "nvidia-cudnn",
)


def phases_for_choice(choice: str) -> tuple[str, ...]:
    """Return ordered install/configure phases for a wizard choice."""
    try:
        return SETUP_PHASES[choice]
    except KeyError as exc:
        raise ValueError(f"unknown setup choice: {choice}") from exc
