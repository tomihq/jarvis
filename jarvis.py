#!/usr/bin/env python3
import argparse
import difflib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from tools.commands import COMMANDS
from settings.config import load_speaker_model

try:
    import openwakeword
    from openwakeword.model import Model as WakeWordModel
except Exception:
    openwakeword = None
    WakeWordModel = None

try:
    from faster_whisper import WhisperModel
except Exception:
    WhisperModel = None

try:
    from speechbrain.inference.speaker import SpeakerRecognition
except Exception:
    SpeakerRecognition = None

SAMPLE_RATE = 16000
WAKE_BLOCK_SAMPLES = 1280  # 80 ms @ 16 kHz, recommended granularity for openWakeWord
CONFIG_PATH = Path.home() / ".config" / "jarvis-assistant" / "config.json"
DATA_DIR = Path.home() / ".local" / "share" / "jarvis-assistant"

#VOICE CONFIG
VOICE_DIR = DATA_DIR / "voice"
VOICE_SAMPLES_DIR = VOICE_DIR / "samples"

VOICE_EMBEDDINGS = VOICE_DIR / "embeddings.npy"
VOICE_PROFILE = VOICE_DIR / "profile.json"

PIPER_MODEL = DATA_DIR / "piper" / "en_US-lessac-medium.onnx"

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



def speak(text: str):
    """Synthesize natural local speech with Piper and play it through PipeWire/PulseAudio."""
    if not text:
        return
    if not PIPER_MODEL.exists():
        print(f"[tts] Piper model not found: {PIPER_MODEL}", file=sys.stderr)
        return

    wav = tempfile.NamedTemporaryFile(prefix="jarvis-tts-", suffix=".wav", delete=False)
    wav.close()
    try:
        print(f"[jarvis] {text}")
        proc = subprocess.run(
            ["piper", "--model", str(PIPER_MODEL), "--output_file", wav.name],
            input=text,
            text=True,
            capture_output=True,
        )
        if proc.returncode != 0:
            print(f"[tts] Piper failed: {proc.stderr.strip()}", file=sys.stderr)
            return
        subprocess.run(["pw-play", wav.name], check=False)
    except FileNotFoundError as exc:
        print(f"[tts] Missing executable: {exc.filename}", file=sys.stderr)
    finally:
        try:
            os.unlink(wav.name)
        except OSError:
            pass


def default_config():
    return {
        "wake_threshold": 0.50,
        "command_seconds": 4.0,
        "cooldown_seconds": 1.0,
        "language": "en",
        "whisper_model": "base.en",
        "speaker_verification": False,
        "speaker_threshold": 0.45,
        "fuzzy_threshold": 0.72,
    }


def ensure_dirs():
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    VOICE_SAMPLES_DIR.mkdir(parents=True, exist_ok=True)


def load_config():
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = default_config()
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
        return cfg
    cfg = default_config()
    cfg.update(json.loads(CONFIG_PATH.read_text()))
    return cfg


def save_config(cfg):
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


def normalize(text: str) -> str:
    out = []
    for c in text.lower():
        out.append(c if c.isalnum() or c.isspace() else " ")
    return " ".join("".join(out).split())


def record_clip(seconds: float) -> np.ndarray:
    print(f"[command] Escuchando {seconds:.1f}s...")
    audio = sd.rec(
        int(seconds * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
    )
    sd.wait()
    return np.squeeze(audio)

def record_command_until_silence(
    max_seconds: float = 6.0,
    silence_seconds: float = 0.45,
    energy_threshold: float = 0.012,
) -> np.ndarray:
    print("[command] Escuchando...")

    block_seconds = 0.05
    block_samples = int(SAMPLE_RATE * block_seconds)

    chunks = []
    speech_started = False
    silence_time = 0.0
    total_time = 0.0

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_samples,
    ) as stream:

        while total_time < max_seconds:
            block, overflowed = stream.read(block_samples)

            if overflowed:
                print("[audio] ⚠ overflow")

            chunk = np.squeeze(block.copy())
            chunks.append(chunk)

            rms = float(np.sqrt(np.mean(chunk ** 2)))

            if rms >= energy_threshold:
                speech_started = True
                silence_time = 0.0

            elif speech_started:
                silence_time += block_seconds

                if silence_time >= silence_seconds:
                    print("[command] Fin de voz detectado.")
                    break

            total_time += block_seconds

    if not chunks:
        return np.array([], dtype=np.float32)

    return np.concatenate(chunks)

def record_command_until_silence(
    max_seconds: float = 4.0,
    silence_seconds: float = 0.45,
    energy_threshold: float = 0.012,
) -> np.ndarray:
    print("[command] Escuchando...")

    block_seconds = 0.05
    block_samples = int(SAMPLE_RATE * block_seconds)

    chunks = []

    speech_started = False
    silence_time = 0.0
    total_time = 0.0

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_samples,
    ) as stream:

        while total_time < max_seconds:
            block, overflowed = stream.read(block_samples)

            chunk = np.squeeze(block.copy())
            chunks.append(chunk)

            # RMS = energía aproximada del bloque
            rms = float(np.sqrt(np.mean(chunk ** 2)))

            if rms >= energy_threshold:
                speech_started = True
                silence_time = 0.0

            elif speech_started:
                silence_time += block_seconds

                if silence_time >= silence_seconds:
                    print("[command] Fin de voz detectado.")
                    break

            total_time += block_seconds

    if not chunks:
        return np.array([], dtype=np.float32)

    return np.concatenate(chunks)


def write_temp_wav(audio: np.ndarray) -> str:
    f = tempfile.NamedTemporaryFile(prefix="jarvis-", suffix=".wav", delete=False)
    f.close()
    sf.write(f.name, audio, SAMPLE_RATE)
    return f.name



def command_prompt() -> str:
    aliases = []
    for spec in COMMANDS.values():
        aliases.extend(spec["aliases"][:2])
    return "Voice assistant commands: " + ", ".join(aliases) + "."


def parse_command(text: str, threshold: float):
    norm = normalize(text)
    if not norm:
        return None, 0.0, None

    # Exact/substring matching first.
    candidates = []
    for action, spec in COMMANDS.items():
        for alias in spec["aliases"]:
            a = normalize(alias)
            if norm == a:
                return action, 1.0, alias
            if a in norm or norm in a:
                candidates.append((0.94, action, alias))

    if candidates:
        return max(candidates, key=lambda x: x[0])[1], max(candidates)[0], max(candidates, key=lambda x: x[0])[2]

    # Then tolerate minor STT errors (e.g. unlock -> unluck).
    best = (0.0, None, None)
    for action, spec in COMMANDS.items():
        for alias in spec["aliases"]:
            score = difflib.SequenceMatcher(None, norm, normalize(alias)).ratio()
            if score > best[0]:
                best = (score, action, alias)

    score, action, alias = best
    if score >= threshold:
        return action, score, alias
    return None, score, alias


def execute_action(action: str, dry_run: bool):
    spec = COMMANDS[action]
    argv = spec["argv"]
    print(f"[action] {action}: {' '.join(argv)}")
    if dry_run:
        print("[dry-run] No ejecuto nada.")
        return 0

    try:
        if spec.get("background"):
            subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return 0
        proc = subprocess.run(argv, text=True, capture_output=True)
        if proc.returncode != 0:
            print(f"[error] Código {proc.returncode}", file=sys.stderr)
            if proc.stderr:
                print(proc.stderr.strip(), file=sys.stderr)
        return proc.returncode
    except FileNotFoundError:
        print(f"[error] No encontré el ejecutable: {argv[0]}", file=sys.stderr)
        return 127


def transcribe(whisper, wav_path: str, language: str) -> str:
    segments, _ = whisper.transcribe(
        wav_path,
        language=language,
        beam_size=1,
        vad_filter=True,
        initial_prompt=command_prompt(),
        condition_on_previous_text=False,
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


def verify_speaker_profile(verifier, wav_path: str):
    if not VOICE_EMBEDDINGS.exists():
        raise RuntimeError(
            "Voice profile doesn't exist."
        )

    embeddings = np.load(
        VOICE_EMBEDDINGS
    )

    profile = json.loads(
        VOICE_PROFILE.read_text()
    )

    current = extract_embedding(
        verifier,
        wav_path,
    )

    scores = embeddings @ current

    mean_score = float(scores.mean())
    max_score = float(scores.max())
    min_score = float(scores.min())

    centroid = embeddings.mean(axis=0)
    centroid /= np.linalg.norm(centroid)

    centroid_score = float(
        np.dot(
            centroid,
            current,
        )
    )

    threshold = profile["threshold"]

    accepted = centroid_score >= threshold

    return {
        "accepted": accepted,
        "score": centroid_score,
        "mean": mean_score,
        "max": max_score,
        "min": min_score,
    }


def load_wakeword_model():
    if openwakeword is None or WakeWordModel is None:
        raise SystemExit("openwakeword no está instalado. Ejecutá ./install.sh")

    print("[model] Cargando openWakeWord + modelo 'hey_jarvis' local...")

    # openWakeWord 0.4.0 (la versión compatible que usamos en Python 3.13)
    # YA incluye los modelos preentrenados dentro del paquete. No hay que llamar
    # download_models()/download_files().
    models = getattr(openwakeword, "models", {})
    jarvis = models.get("hey_jarvis") if isinstance(models, dict) else None
    model_path = jarvis.get("model_path") if isinstance(jarvis, dict) else None

    if model_path and os.path.exists(model_path):
        # API de openWakeWord 0.4.x
        return WakeWordModel(wakeword_model_paths=[model_path])

    # Fallback para versiones más nuevas, por si el entorno ya tiene una distinta.
    try:
        return WakeWordModel(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    except TypeError:
        pass

    # Último fallback: algunas versiones cargan todos los modelos preentrenados
    # al construir Model() sin argumentos. wait_for_jarvis() filtrará Jarvis.
    try:
        return WakeWordModel()
    except Exception as exc:
        raise SystemExit(f"No pude cargar el modelo wake-word Jarvis: {exc}") from exc


def wait_for_jarvis(wake_model, threshold: float):
    print("[wake] Esperando 'Hey Jarvis' / 'Jarvis'... Ctrl+C para salir.")
    last_print = 0.0

    def callback(indata, frames, time_info, status):
        if status:
            print(f"[audio] {status}", file=sys.stderr)

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=WAKE_BLOCK_SAMPLES,
    ) as stream:
        while True:
            audio, overflowed = stream.read(WAKE_BLOCK_SAMPLES)
            if overflowed:
                pass
            frame = np.asarray(audio[:, 0], dtype=np.int16)
            prediction = wake_model.predict(frame)

            jarvis_scores = [
                float(score)
                for name, score in prediction.items()
                if "jarvis" in str(name).lower()
            ]
            if not jarvis_scores:
                raise RuntimeError(
                    "openWakeWord no expuso un modelo Jarvis. "
                    "Probá actualizar openwakeword o usá un modelo custom."
                )

            score = max(jarvis_scores)
            now = time.time()
            if score >= 0.15 and now - last_print > 0.25:
                print(f"[wake] jarvis score={score:.3f}")
                last_print = now

            if score >= threshold:
                print(f"[wake] ✓ Jarvis detectado (score={score:.3f})")
                # Avoid carrying activation state into the next round when supported.
                try:
                    wake_model.reset()
                except Exception:
                    pass
                return score


def load_whisper(cfg):
    if WhisperModel is None:
        raise SystemExit("faster-whisper no está instalado.")
    print(f"[model] Cargando Whisper '{cfg['whisper_model']}'...")
    return WhisperModel(cfg["whisper_model"], device="cpu", compute_type="int8")

def load_verifier(cfg):
    if not VOICE_EMBEDDINGS.exists():
        raise SystemExit(
            "\n🤖 I don't know who you are yet.\n"
            "Configure your voice first:\n\n"
            "    make voice\n"
        )

    if not VOICE_PROFILE.exists():
        raise SystemExit(
            "Voice profile is incomplete. Run: make voice"
        )

    return load_speaker_model()


def process_one_command(cfg, whisper, verifier, dry_run: bool):
    audio = record_command_until_silence(cfg["command_seconds"])
    wav = write_temp_wav(audio)
    try:
        text = transcribe(whisper, wav, cfg["language"])
        print(f"[stt] '{text}'")

        if is_goodbye(text):
            print("[jarvis] Goodbye detected.")
            if not dry_run:
                speak("Goodbye.")
            return "goodbye"

        if verifier is not None:
            result = verify_speaker_profile(
                verifier,
                wav,
            )

            print(
                "[speaker] "
                f"score={result['score']:.3f} "
                f"mean={result['mean']:.3f} "
                f"range={result['min']:.3f}-{result['max']:.3f}"
            )

            if not result["accepted"]:
                print(
                    "[reject] La voz no coincide suficientemente."
                )
                return 3

        action, score, alias = parse_command(text, cfg["fuzzy_threshold"])
        if action is None:
            print(f"[reject] No entendí el comando. Mejor match: {alias!r} ({score:.2f})")
            return 2

        print(f"[intent] {action} (match={alias!r}, score={score:.2f})")
        result = execute_action(action, dry_run)
        if result == 0 and not dry_run:
            speak(RESPONSES.get(action, "Done."))
        return result
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass


def enroll(seconds: float):
    ensure_dirs()
    cfg = load_config()
    print("[enroll] Decí cualquier frase natural durante varios segundos.")
    audio = record_command_until_silence(seconds)
    sf.write(VOICE_REF, audio, SAMPLE_RATE)
    cfg["speaker_verification"] = True
    save_config(cfg)
    print(f"[ok] Referencia guardada en {VOICE_REF}")
    print("[ok] Speaker verification activado.")

def run(args):
    cfg = load_config()
    wake = load_wakeword_model()
    whisper = load_whisper(cfg)
    verifier = load_verifier(cfg)

    while True:
        wait_for_jarvis(
            wake,
            cfg["wake_threshold"]
        )

        print("[jarvis] ✓ Session active")

        time.sleep(0.15)

        while True:
            result = process_one_command(
                cfg,
                whisper,
                verifier,
                args.dry_run,
            )

            if result == "goodbye":
                print("[jarvis] Sleeping...")
                time.sleep(1.0)
                break

            time.sleep(0.10)

        if args.once:
            return 0

        time.sleep(cfg["cooldown_seconds"])


def main():
    parser = argparse.ArgumentParser(description="Jarvis: wake word + local command assistant for Ubuntu")
    parser.add_argument("--once", action="store_true", help="procesar una activación y salir")
    parser.add_argument("--loop", action="store_true", help="escuchar continuamente (default)")
    parser.add_argument("--dry-run", action="store_true", help="reconocer sin ejecutar acciones")
    parser.add_argument("--enroll", action="store_true", help="registrar muestra de voz")
    parser.add_argument("--seconds", type=float, default=7.0, help="segundos para enrollment")
    parser.add_argument("--show-config", action="store_true")
    parser.add_argument("--list-actions", action="store_true")
    args = parser.parse_args()

    if args.show_config:
        print(CONFIG_PATH)
        print(json.dumps(load_config(), indent=2))
        return 0
    if args.list_actions:
        for name, spec in COMMANDS.items():
            print(f"{name:12} -> {', '.join(spec['aliases'][:4])}")
        return 0
    if args.enroll:
        verifier = load_speaker_model()
        enroll_voice_profile(
            verifier,
            samples_required=8,
            seconds=args.seconds,
        )

        return 0
    return run(args)

def is_goodbye(text: str) -> bool:
    text = text.lower().strip()

    goodbye_phrases = [
        "bye jarvis",
        "goodbye jarvis",
        "bye",
        "goodbye",
        "that's all",
        "stop listening",
        "go to sleep",
        "sleep jarvis",
    ]

    return any(phrase in text for phrase in goodbye_phrases)


if __name__ == "__main__":
    raise SystemExit(main())