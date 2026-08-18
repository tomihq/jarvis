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

from commands import COMMANDS, capabilities_speech, print_capabilities
from features.audio.audio import (
    enroll_voice_profile,
    extract_embedding,
    has_minimum_audio,
)
from features.audio.config import load_speaker_model
from features.audio.recording import normalize_audio, record_command_until_silence
from config import (
    CONFIG_PATH,
    DEFAULT_HOME_CITY,
    DEFAULT_HOME_COUNTRY,
    DEFAULT_TTS_VOICE,
    DEFAULT_USER_NAME,
    GREETING_PHRASES,
    RESPONSES,
    SAMPLE_RATE,
    TTS_MESSAGES,
    VOICE_EMBEDDINGS,
    VOICE_PROFILE,
    WAKE_BLOCK_SAMPLES,
    ensure_dirs,
    DATA_DIR,
)
from agents.agent import Agent
from features.session.session_memory import SessionMemory
from features.audio.tts import speak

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


def tts_enabled(cfg, dry_run: bool) -> bool:
    return cfg.get("tts_enabled", True) and not dry_run


def user_name(cfg) -> str:
    return cfg.get("user_name") or DEFAULT_USER_NAME


def greeting_message(cfg) -> str:
    return TTS_MESSAGES["greeting"].format(name=user_name(cfg))


def default_config():
    return {
        "wake_threshold": 0.50,
        "command_seconds": 4.0,
        "cooldown_seconds": 1.0,
        "language": "en",
        "whisper_model": "base.en",
        "speaker_verification": True,
        "speaker_threshold": 0.45,
        "fuzzy_threshold": 0.72,
        "user_name": DEFAULT_USER_NAME,
        "tts_enabled": True,
        "tts_voice": DEFAULT_TTS_VOICE,
        "home_city": DEFAULT_HOME_CITY,
        "home_country": DEFAULT_HOME_COUNTRY,
        "calendar_timezone": "America/Argentina/Buenos_Aires",
    }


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

def write_temp_wav(audio: np.ndarray) -> str:
    f = tempfile.NamedTemporaryFile(prefix="jarvis-", suffix=".wav", delete=False)
    f.close()
    sf.write(f.name, audio, SAMPLE_RATE)
    return f.name


def command_prompt() -> str:
    aliases = []

    for spec in COMMANDS.values():
        aliases.extend(spec["aliases"][:2])

    return (
        "Jarvis voice assistant. "
        "Possible system commands include: "
        + ", ".join(aliases)
        + ". The user may also ask general questions."
    )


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
    if spec.get("info_only"):
        print(f"[action] {action}: info")
        print_capabilities()
        return 0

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


def speaker_accept_threshold(cfg, profile: dict) -> float:
    profile_threshold = float(profile.get("threshold", 0.65))
    config_threshold = float(cfg.get("speaker_threshold", 0.45))
    return min(profile_threshold, config_threshold)


def verify_speaker_profile(verifier, wav_path: str, threshold: float):
    if not VOICE_EMBEDDINGS.exists():
        raise RuntimeError(
            "Voice profile doesn't exist."
        )

    embeddings = np.load(
        VOICE_EMBEDDINGS
    )

    try:
        current = extract_embedding(
            verifier,
            wav_path,
        )
    except ValueError:
        return {
            "accepted": False,
            "score": 0.0,
            "mean": 0.0,
            "max": 0.0,
            "min": 0.0,
            "threshold": threshold,
        }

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

    accepted = centroid_score >= threshold

    return {
        "accepted": accepted,
        "score": centroid_score,
        "mean": mean_score,
        "max": max_score,
        "min": min_score,
        "threshold": threshold,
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
    speak("Hey, I'm Jarvis. What's up?", enabled=True,)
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


def process_one_command(cfg, whisper, verifier, dry_run: bool, greeted: bool, agent: Agent, memory: SessionMemory):
    audio = record_command_until_silence(cfg["command_seconds"])

    if not has_minimum_audio(audio):
        print("[reject] No se detectó voz clara.")
        return 2, greeted

    audio = normalize_audio(audio)
    wav = write_temp_wav(audio)

    try:
        # ─────────────────────────────────────────
        # Speech-to-text
        # ─────────────────────────────────────────

        text = transcribe(
            whisper,
            wav,
            cfg["language"],
        )

        print(f"[Tom] '{text}'")

        # ─────────────────────────────────────────
        # Session control
        # ─────────────────────────────────────────

        if is_goodbye(text):
            print("[jarvis] Goodbye detected.")

            speak(
                TTS_MESSAGES["goodbye"],
                enabled=tts_enabled(cfg, dry_run),
            )

            return "goodbye", greeted

        # ─────────────────────────────────────────
        # Speaker verification
        # ─────────────────────────────────────────

        if cfg.get("speaker_verification") and verifier is not None:
            profile = json.loads(
                VOICE_PROFILE.read_text()
            )

            accept_threshold = speaker_accept_threshold(
                cfg,
                profile,
            )

            result = verify_speaker_profile(
                verifier,
                wav,
                accept_threshold,
            )

            print(
                "[speaker] "
                f"score={result['score']:.3f} "
                f"threshold={result['threshold']:.3f} "
                f"mean={result['mean']:.3f} "
                f"range={result['min']:.3f}-{result['max']:.3f}"
            )

            if not result["accepted"]:
                print(
                    "[reject] La voz no coincide suficientemente."
                )

                speak(
                    TTS_MESSAGES["voice_rejected"],
                    enabled=tts_enabled(cfg, dry_run),
                )

                return 3, greeted

        # ─────────────────────────────────────────
        # Greetings
        # ─────────────────────────────────────────

        if is_greeting(text):
            message = (
                TTS_MESSAGES["follow_up"]
                if greeted
                else greeting_message(cfg)
            )

            memory.remember_user(text)
            memory.remember_assistant(message)

            speak(
                message,
                enabled=tts_enabled(cfg, dry_run),
            )

            return 0, True

        # ─────────────────────────────────────────
        # Deterministic commands
        # FAST PATH — no LLM
        # ─────────────────────────────────────────

        action, score, alias = parse_command(
            text,
            cfg["fuzzy_threshold"],
        )

        if action is not None:
            print(
                f"[intent] {action} "
                f"(match={alias!r}, score={score:.2f})"
            )

            # Aunque no pase por Qwen, forma parte de la sesión.
            memory.remember_user(text)

            result = execute_action(
                action,
                dry_run,
            )

            if result == 0:
                if COMMANDS[action].get("info_only"):
                    response = capabilities_speech()
                else:
                    response = RESPONSES.get(action, "Done.")

                memory.remember_assistant(response)

                if not dry_run:
                    speak(
                        response,
                        enabled=tts_enabled(cfg, dry_run),
                    )

            else:
                response = TTS_MESSAGES["action_failed"]

                memory.remember_assistant(response)

                if not dry_run:
                    speak(
                        response,
                        enabled=tts_enabled(cfg, dry_run),
                    )

            return result, greeted

        # ─────────────────────────────────────────
        # LLM fallback
        # SLOW PATH — Ollama
        # ─────────────────────────────────────────

        print(
            "[agent] No deterministic intent found. "
            f"Best match={alias!r} score={score:.2f}"
        )

        if dry_run:
            print(
                f"[dry-run] Would send to agent: {text!r}"
            )
            return 0, greeted

        try:
            response = agent.ask(
                text,
            )

        except Exception as exc:
            print(
                f"[agent:error] {exc}"
            )

            speak(
                "I couldn't process that request.",
                enabled=tts_enabled(cfg, dry_run),
            )

            return 2, greeted

        if not response:
            print("[agent] Empty response.")

            speak(
                TTS_MESSAGES["command_unknown"],
                enabled=tts_enabled(cfg, dry_run),
            )

            return 2, greeted

        speak(
            response,
            enabled=tts_enabled(cfg, dry_run),
        )

        return 0, greeted

    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass


def run(args):
    cfg = load_config()
    wake = load_wakeword_model()
    whisper = load_whisper(cfg)
    verifier = load_verifier(cfg) if cfg.get("speaker_verification") else None

    while True:
        wait_for_jarvis(
            wake,
            cfg["wake_threshold"],
        )

        print("[jarvis] ✓ Session active")

        memory = SessionMemory()
        agent = Agent(cfg, memory)

        if tts_enabled(cfg, args.dry_run):
            message = greeting_message(cfg)
            memory.remember_assistant(message)
            speak(message)
            greeted = True
        else:
            greeted = False

        time.sleep(0.15)

        while True:
            result, greeted = process_one_command(
                cfg,
                whisper,
                verifier,
                args.dry_run,
                greeted,
                agent,
                memory
            )

            if result == "goodbye":
                print("[jarvis] Sleeping...")
                memory.reset()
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
    parser.add_argument(
        "--calendar-auth",
        action="store_true",
        help="conectar Google Calendar (OAuth)",
    )
    args = parser.parse_args()

    if args.calendar_auth:
        from tools.calendar import authenticate

        authenticate()
        return 0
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


def is_greeting(text: str) -> bool:
    norm = normalize(text)
    if not norm:
        return False
    return any(phrase in norm for phrase in GREETING_PHRASES)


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