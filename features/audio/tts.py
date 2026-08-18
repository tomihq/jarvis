import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

from config import PIPER_DIR, PIPER_MODEL, ensure_dirs

PIPER_CONFIG = PIPER_MODEL.with_suffix(".onnx.json")
PIPER_CONFIG_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/"
    "en/en_US/lessac/medium/en_US-lessac-medium.onnx.json"
)

_voice = None


def ensure_piper_config() -> bool:
    if PIPER_CONFIG.exists():
        return True
    if not PIPER_MODEL.exists():
        return False

    ensure_dirs()
    print("[tts] Descargando config de Piper...")
    try:
        urllib.request.urlretrieve(PIPER_CONFIG_URL, PIPER_CONFIG)
        return PIPER_CONFIG.exists()
    except Exception as exc:
        print(f"[tts] No pude descargar config de Piper: {exc}", file=sys.stderr)
        return False


def _load_voice():
    global _voice
    if _voice is not None:
        return _voice

    if not PIPER_MODEL.exists():
        return None
    if not ensure_piper_config():
        return None

    try:
        from piper import PiperVoice
    except ImportError:
        print(
            "[tts] piper-tts no instalado. Ejecutá: make install",
            file=sys.stderr,
        )
        return None

    _voice = PiperVoice.load(str(PIPER_MODEL), str(PIPER_CONFIG))
    return _voice


def _play_wav(path: str) -> bool:
    for player in ("pw-play", "paplay", "aplay"):
        if shutil.which(player):
            proc = subprocess.run(
                [player, path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if proc.returncode == 0:
                return True
    return False


def speak(text: str, enabled: bool = True) -> bool:
    if not enabled or not text:
        return False

    voice = _load_voice()
    if voice is None:
        print(f"[tts] (sin voz) {text}")
        return False

    wav = tempfile.NamedTemporaryFile(prefix="jarvis-tts-", suffix=".wav", delete=False)
    wav.close()
    try:
        print(f"[jarvis] {text}")
        with wave.open(wav.name, "wb") as wf:
            voice.synthesize_wav(text, wf)

        if not _play_wav(wav.name):
            print("[tts] No encontré reproductor de audio (pw-play/paplay/aplay).", file=sys.stderr)
            return False
        return True
    except Exception as exc:
        print(f"[tts] Error: {exc}", file=sys.stderr)
        return False
    finally:
        try:
            Path(wav.name).unlink(missing_ok=True)
        except OSError:
            pass
