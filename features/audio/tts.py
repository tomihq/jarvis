import json
import sys
import urllib.request
import wave
from pathlib import Path

import config
from config import (
    DEFAULT_TTS_VOICE,
    PIPER_BASE_URL,
    PIPER_VOICES,
    ensure_dirs,
    piper_config_path,
    piper_model_path,
)
from features.plain_text import plain_for_speech

_voice = None
_loaded_voice_id = None


def _configured_voice_id() -> str:
    if config.CONFIG_PATH.exists():
        try:
            cfg = json.loads(config.CONFIG_PATH.read_text())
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


def sanitize_for_tts(text: str) -> str:
    """Strip Markdown and decorative symbols before Piper synthesizes."""
    return plain_for_speech(text)


last_spoken_text = ""


def _sentences(text: str) -> list[str]:
    import re

    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks = [part.strip() for part in parts if part.strip()]
    return chunks or [text.strip()]


def _synth_pcm(voice, sentence: str) -> tuple[bytes, int]:
    """One chunk in memory. Nothing is left on disk."""
    import io

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        voice.synthesize_wav(sentence, wf)
    buf.seek(0)
    with wave.open(buf, "rb") as wf:
        return wf.readframes(wf.getnframes()), wf.getframerate()


def pcm16_to_float(pcm: bytes):
    """int16 wav samples → float in [-1, 1]. The stream clips anything above 1."""
    import numpy as np

    if not pcm:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def _play_pcm(pcm: bytes, rate: int, spans, full_text: str) -> str:
    import time

    import sounddevice as sd

    from features.audio.barge import output_gain
    from features.audio.spoken_prefix import audible_frame_count, spoken_text
    from state.barge_config import PLAYBACK_SAFETY_MS
    from state.turn_gate import turn_gate

    samples = pcm16_to_float(pcm)
    cursor = 0
    delivered = 0
    if turn_gate.phase == "thinking":
        turn_gate.mark(turn_gate.turn_id, "speaking")

    def callback(outdata, frames, _time_info, _status) -> None:
        nonlocal cursor, delivered
        if turn_gate.cancelled:
            outdata.fill(0)
            raise sd.CallbackStop
        take = min(frames, max(0, len(samples) - cursor))
        if take:
            outdata[:take, 0] = samples[cursor : cursor + take] * output_gain()
        if take < frames:
            outdata[take:, 0] = 0
            cursor += take
            delivered += take
            raise sd.CallbackStop
        cursor += take
        delivered += take

    with sd.OutputStream(
        samplerate=rate,
        channels=1,
        dtype="float32",
        latency="low",
        callback=callback,
    ) as stream:
        latency = stream.latency
        if isinstance(latency, (tuple, list)):
            latency = latency[-1]
        latency_frames = int(float(latency or 0) * rate)
        from features.audio.barge import poll_push_key

        while cursor < len(samples) and not turn_gate.cancelled:
            poll_push_key()
            time.sleep(0.02)
        safety = int(PLAYBACK_SAFETY_MS / 1000.0 * rate)
        audible = audible_frame_count(
            delivered,
            latency_frames=latency_frames,
            safety_frames=safety,
        )
    if not turn_gate.cancelled:
        return full_text
    return spoken_text(spans, audible)


def speak(text: str, enabled: bool = True) -> bool:
    global last_spoken_text
    if not enabled or not text:
        return False

    text = sanitize_for_tts(text)
    if not text:
        return False

    voice = _load_voice()
    if voice is None:
        print(f"[tts] (sin voz) {text}")
        last_spoken_text = text
        return False

    import threading

    from features.audio.barge import monitor_while_speaking, poll_push_key
    from features.audio.spoken_prefix import AudioSpan
    from features.ui.events import bus
    from state.turn_gate import turn_gate

    bus.begin_speak()
    turn_gate.begin_playback()
    mic_stop = threading.Event()
    mic = threading.Thread(
        target=monitor_while_speaking,
        args=(mic_stop,),
        daemon=True,
    )
    mic.start()
    try:
        print(f"[jarvis] {text}")
        pcm = b""
        spans: list[AudioSpan] = []
        rate = 22050
        frame = 0
        for sentence in _sentences(text):
            if turn_gate.cancelled:
                break
            poll_push_key()
            chunk, rate = _synth_pcm(voice, sentence)
            count = len(chunk) // 2
            spans.append(AudioSpan(frame, frame + count, sentence))
            pcm += chunk
            frame += count
        if turn_gate.cancelled or not pcm:
            last_spoken_text = ""
            return True
        last_spoken_text = _play_pcm(pcm, rate, spans, text)
        return True
    except Exception as exc:
        print(f"[tts] Error: {exc}", file=sys.stderr)
        last_spoken_text = text
        return False
    finally:
        mic_stop.set()
        mic.join(timeout=0.5)
        turn_gate.end_playback()
        bus.end_speak()
