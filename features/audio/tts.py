import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

from config import (
    CONFIG_PATH,
    DEFAULT_TTS_VOICE,
    PIPER_BASE_URL,
    PIPER_VOICES,
    ensure_dirs,
    piper_config_path,
    piper_model_path,
)

_voice = None
_loaded_voice_id = None


def _configured_voice_id() -> str:
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text())
            voice_id = cfg.get("tts_voice", DEFAULT_TTS_VOICE)
            if voice_id in PIPER_VOICES:
                return voice_id
            print(
                f"[tts] Voz desconocida '{voice_id}', usando {DEFAULT_TTS_VOICE}.",
                file=sys.stderr,
            )
        except (json.JSONDecodeError, OSError):
            pass
    return DEFAULT_TTS_VOICE


def _download_file(url: str, dest: Path) -> bool:
    try:
        urllib.request.urlretrieve(url, dest)
        return dest.exists() and dest.stat().st_size > 0
    except Exception as exc:
        print(f"[tts] No pude descargar {dest.name}: {exc}", file=sys.stderr)
        return False


def ensure_piper_voice(voice_id: str | None = None) -> str | None:
    voice_id = voice_id or _configured_voice_id()
    locale = PIPER_VOICES.get(voice_id)
    if locale is None:
        return None

    model_path = piper_model_path(voice_id)
    config_path = piper_config_path(voice_id)
    ensure_dirs()

    base = f"{PIPER_BASE_URL}/{locale}/{voice_id}"
    if not model_path.exists():
        print(f"[tts] Descargando voz {voice_id}...")
        if not _download_file(f"{base}.onnx", model_path):
            return None

    if not config_path.exists():
        print(f"[tts] Descargando config de {voice_id}...")
        if not _download_file(f"{base}.onnx.json", config_path):
            return None

    return voice_id


def _load_voice():
    global _voice, _loaded_voice_id

    voice_id = ensure_piper_voice()
    if voice_id is None:
        return None

    if _voice is not None and _loaded_voice_id == voice_id:
        return _voice

    try:
        from piper import PiperVoice
    except ImportError:
        print(
            "[tts] piper-tts no instalado. Ejecutá: make install",
            file=sys.stderr,
        )
        return None

    model_path = piper_model_path(voice_id)
    config_path = piper_config_path(voice_id)
    _voice = PiperVoice.load(str(model_path), str(config_path))
    _loaded_voice_id = voice_id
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


import unicodedata


import unicodedata


def sanitize_for_tts(text: str) -> str:
    cleaned = []

    for char in text:
        category = unicodedata.category(char)

        if category in ("So", "Sk"):
            continue

        if category == "Cf":
            continue

        cleaned.append(char)

    return "".join(cleaned).strip()

    

def speak(text: str, enabled: bool = True) -> bool:
    print(f"[BEFORE SANITIZING] {text}")
    if not enabled or not text:
        return False

    text = sanitize_for_tts(text)

    if not text:
        return False

    voice = _load_voice()
    if voice is None:
        print(f"[tts] (sin voz) {text}")
        return False

    from features.ui.events import bus

    wav = tempfile.NamedTemporaryFile(prefix="jarvis-tts-", suffix=".wav", delete=False)
    wav.close()
    bus.begin_speak()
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
        bus.end_speak()
        try:
            Path(wav.name).unlink(missing_ok=True)
        except OSError:
            pass
