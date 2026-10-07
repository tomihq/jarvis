#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _early_profile_from_argv(argv: list[str] | None = None) -> None:
    """Set JARVIS_PROFILE from --profile before path-dependent imports."""
    args = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--profile" and i + 1 < len(args):
            os.environ["JARVIS_PROFILE"] = args[i + 1]
            return
        if a.startswith("--profile="):
            os.environ["JARVIS_PROFILE"] = a.split("=", 1)[1]
            return
        i += 1


_early_profile_from_argv()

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
from features.audio.recording import (
    normalize_audio,
    record_command_adaptive,
    record_command_until_silence,
)
from config import (
    CONFIG_PATH,
    DEFAULT_USER_NAME,
    GREETING_PHRASES,
    RESPONSES,
    SAMPLE_RATE,
    TTS_MESSAGES,
    VOICE_EMBEDDINGS,
    VOICE_PROFILE,
    WAKE_BLOCK_SAMPLES,
    apply_profile,
    default_config as _default_config,
    ensure_dirs,
    DATA_DIR,
)
from agents.agent import Agent, TOOLS
from agents.intent_router import IntentRouter
from features.audio.speaker import speaker_accept_threshold, verify_current_speaker, verify_speaker_profile
from features.audio.tts import speak
from features.session.auth_session import AuthSession, SESSION_TIMEOUT
from features.ui.events import bus
from features.ui.server import UiServer
from state.jarvis_state import JarvisState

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
    return _default_config()


def load_config():
    ensure_dirs()
    if not CONFIG_PATH.exists():
        cfg = default_config()
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
        return cfg
    cfg = default_config()
    cfg.update(json.loads(CONFIG_PATH.read_text()))
    if not (cfg.get("user_name") or "").strip():
        cfg["user_name"] = DEFAULT_USER_NAME
    if "models" not in cfg:
        from config import default_models_config

        cfg["models"] = default_models_config()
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
    actions = [
        spec["summary"]
        for spec in COMMANDS.values()
    ]

    return (
        "Jarvis voice assistant. "
        "The user may request computer actions such as: "
        + ", ".join(actions)
        + ". The user may also have normal conversations "
        "and ask general questions."
    )


def execute_action(action: str, dry_run: bool):
    spec = COMMANDS[action]
    if spec.get("info_only"):
        print(f"[action] {action}: info")
        print_capabilities()
        return 0

    if spec.get("call"):
        tool_name = spec["call"]
        print(f"[action] {action}: tool {tool_name}")
        if dry_run:
            print("[dry-run] No ejecuto nada.")
            return 0
        tool = TOOLS.get(tool_name)
        if tool is None:
            print(f"[error] Unknown tool: {tool_name}", file=sys.stderr)
            return 127
        try:
            tool()
            return 0
        except Exception as exc:
            print(f"[error] {tool_name} failed: {exc}", file=sys.stderr)
            return 1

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


def reject_unrecognized_voice(cfg, dry_run: bool) -> None:
    print("[reject] La voz no coincide suficientemente.")

    rejected = TTS_MESSAGES["voice_rejected"]
    bus.add_transcript("assistant", rejected)
    speak(
        rejected,
        enabled=tts_enabled(cfg, dry_run),
    )
    bus.set_state("listening")


def action_requires_admin_voice(action: str) -> bool:
    return bool(COMMANDS[action].get("dangerous"))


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


def transcribe_audio(whisper, audio: np.ndarray, language: str) -> str:
    if audio is None or len(audio) == 0:
        return ""

    wav = write_temp_wav(audio)
    try:
        return transcribe(whisper, wav, language)
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass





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


def wait_for_jarvis(
    wake_model,
    threshold: float,
    *,
    system_queue=None,
    pending_reminders=None,
    on_system_event=None,
):
    """Block until wake word, or return after delivering a system reminder.

    Returns ("wake", score) or ("reminder", None).
    """

    print(
        "[wake] Esperando "
        "'Hey Jarvis' / 'Jarvis'... "
        "Ctrl+C para salir."
    )

    last_print = 0.0
    lock_check_frames = 0

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=WAKE_BLOCK_SAMPLES,
    ) as stream:

        while True:
            if on_system_event is not None:
                has_queued = (
                    system_queue is not None
                    and not system_queue.empty()
                )
                has_pending = bool(pending_reminders)
                # Pending unlock: re-check ~1/s (12 frames @ 80ms).
                lock_check_frames += 1
                due_pending_check = has_pending and lock_check_frames >= 12
                if due_pending_check:
                    lock_check_frames = 0
                if has_queued or due_pending_check:
                    delivered = on_system_event()
                    if delivered:
                        return "reminder", None

            audio, overflowed = stream.read(
                WAKE_BLOCK_SAMPLES
            )

            if overflowed:
                pass

            frame = np.asarray(
                audio[:, 0],
                dtype=np.int16,
            )

            prediction = wake_model.predict(frame)

            jarvis_scores = [
                float(score)
                for name, score in prediction.items()
                if "jarvis" in str(name).lower()
            ]

            if not jarvis_scores:
                raise RuntimeError(
                    "openWakeWord no expuso "
                    "un modelo Jarvis."
                )

            score = max(jarvis_scores)

            now = time.time()

            if (
                score >= 0.15
                and now - last_print > 0.25
            ):
                print(
                    f"[wake] "
                    f"jarvis score={score:.3f}"
                )

                last_print = now

            if score >= threshold:

                print(
                    f"[wake] ✓ Jarvis detectado "
                    f"(score={score:.3f})"
                )

                try:
                    wake_model.reset()
                except Exception:
                    pass

                return "wake", score


def load_whisper(cfg):
    if WhisperModel is None:
        raise SystemExit("faster-whisper no está instalado.")

    print(
        f"[model] Cargando Whisper "
        f"'{cfg['whisper_model']}' en GPU..."
    )

    return WhisperModel(
        cfg["whisper_model"],
        device="cuda",
        compute_type="float16" ,
    )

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


def process_one_command(
    cfg,
    whisper,
    verifier,
    dry_run: bool,
    greeted: bool,
    agent: Agent,
    state: JarvisState,
    router: IntentRouter,
    session: AuthSession,
    idle_timeout_seconds: float,
    should_interrupt=None,
):
    bus.set_state("listening")

    partial_text = ""
    interrupted = False
    if cfg.get("endpointing_enabled", True):
        def _partial(audio_buf: np.ndarray) -> str:
            return transcribe_audio(
                whisper,
                normalize_audio(audio_buf),
                cfg["language"],
            )

        audio, partial_text, idle_timed_out, interrupted = (
            record_command_adaptive(
                max_seconds=cfg["command_seconds"],
                soft_silence_seconds=float(
                    cfg.get("soft_silence_seconds", 0.9)
                ),
                hard_silence_seconds=float(
                    cfg.get("hard_silence_seconds", 2.2)
                ),
                transcribe_partial=_partial,
                idle_timeout_seconds=idle_timeout_seconds,
                should_interrupt=should_interrupt,
            )
        )
    else:
        audio = record_command_until_silence(
            cfg["command_seconds"],
            idle_timeout_seconds=idle_timeout_seconds,
        )
        idle_timed_out = not has_minimum_audio(audio)

    if interrupted:
        bus.set_state("listening")
        return "system_event", greeted

    if not has_minimum_audio(audio):
        bus.set_state("listening")
        if idle_timed_out:
            return "idle_timeout", greeted
        return 2, greeted

    audio = normalize_audio(audio)
    wav = write_temp_wav(audio)

    try:
        # ─────────────────────────────────────────
        # Speech-to-text
        # ─────────────────────────────────────────

        bus.set_state("thinking")
        start = time.perf_counter()

        if partial_text:
            text = partial_text
            print(
                f"[timing] whisper="
                f"{(time.perf_counter() - start) * 1000:.1f}ms "
                f"(reused partial)"
            )
        else:
            text = transcribe(
                whisper,
                wav,
                cfg["language"],
            )
            print(
                f"[timing] whisper="
                f"{(time.perf_counter() - start) * 1000:.1f}ms"
            )

        print(f"[{user_name(cfg)}] '{text}'")
        text = (text or "").strip()
        if not text:
            bus.set_state("listening")
            return 2, greeted

        bus.add_transcript("user", text)

        # ─────────────────────────────────────────
        # Session control
        # ─────────────────────────────────────────

        if is_goodbye(text):
            print("[jarvis] Goodbye detected.")

            goodbye = TTS_MESSAGES["goodbye"]
            bus.add_transcript("assistant", goodbye)
            speak(
                goodbye,
                enabled=tts_enabled(cfg, dry_run),
            )
            # reset_session runs in the outer loop; notice spoken there.

            return "goodbye", greeted

        # ─────────────────────────────────────────
        # Speaker verification (session gate)
        # ─────────────────────────────────────────

        voice_verified = False

        if not session.is_authenticated():
            if not verify_current_speaker(
                cfg,
                verifier,
                wav,
            ):
                reject_unrecognized_voice(cfg, dry_run)
                return 3, greeted

            session.refresh()
            voice_verified = True

        # ─────────────────────────────────────────
        # Greetings
        # ─────────────────────────────────────────

        if is_greeting(text):
            message = (
                TTS_MESSAGES["follow_up"]
                if greeted
                else greeting_message(cfg)
            )

            bus.add_transcript("assistant", message)
            speak(
                message,
                enabled=tts_enabled(cfg, dry_run),
            )

            bus.set_state("listening")
            return 0, True

        # ─────────────────────────────────────────
        # Semantic command router
        # FAST PATH
        # ─────────────────────────────────────────

        action = router.detect(text)

        if action is not None:
            print(
                f"[intent] {action} "
                "(semantic router)"
            )

            # Always re-check voice for dangerous actions,
            # even if the session is already open.
            if action_requires_admin_voice(action) and not voice_verified:
                print(
                    f"[speaker] Re-checking voice for "
                    f"dangerous action '{action}'"
                )
                if not verify_current_speaker(
                    cfg,
                    verifier,
                    wav,
                ):
                    reject_unrecognized_voice(cfg, dry_run)
                    return 3, greeted

            result = execute_action(
                action,
                dry_run,
            )

            state.session.remember_action(
                action=action,
                success=result == 0,
            )

            if result == 0:
                if COMMANDS[action].get("info_only"):
                    response = capabilities_speech()
                else:
                    response = RESPONSES.get(
                        action,
                        "Done.",
                    )
            else:
                response = TTS_MESSAGES["action_failed"]

            if not dry_run:
                bus.add_transcript("assistant", response)
                speak(
                    response,
                    enabled=tts_enabled(cfg, dry_run),
                )

            bus.set_state("listening")
            return result, greeted

        # ─────────────────────────────────────────
        # Conversational Agent
        # SLOW PATH
        # ─────────────────────────────────────────

        print(
            "[agent] No local action detected. "
            "Sending to conversational agent."
        )

        if dry_run:
            print(
                f"[dry-run] Would send to agent: {text!r}"
            )
            bus.set_state("listening")
            return 0, greeted

        try:
            response = agent.ask(text)

        except Exception as exc:
            print(f"[agent:error] {exc}")

            fallback = "I couldn't process that request."
            bus.add_transcript("assistant", fallback)
            speak(
                fallback,
                enabled=tts_enabled(cfg, dry_run),
            )

            bus.set_state("listening")
            return 2, greeted

        if not response:
            print("[agent] Empty response.")

            unknown = TTS_MESSAGES["command_unknown"]
            bus.add_transcript("assistant", unknown)
            speak(
                unknown,
                enabled=tts_enabled(cfg, dry_run),
            )

            bus.set_state("listening")
            return 2, greeted

        bus.add_transcript("assistant", response)
        speak(
            response,
            enabled=tts_enabled(cfg, dry_run),
        )

        bus.set_state("listening")
        return 0, greeted

    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass

def run(args):
    cfg = load_config()

    # ─────────────────────────────────────────
    # Application startup
    # ─────────────────────────────────────────

    ui = UiServer()
    ui.start()

    from tools.spotify import PlaybackPoller

    spotify_poller = PlaybackPoller()
    spotify_poller.start()

    from config import DEFAULT_DELAYED_JOBS_PATH, TASKS_DIR
    from scheduling.delayed_job_service import DelayedJobService
    from scheduling.delivery import (
        drain_system_events,
        offer_deferred_recovery,
    )
    from scheduling.execution_policy import SessionLockProbe
    from scheduling.system_queue import SystemEventQueue
    from state.delayed_job_store import DelayedJobStore
    from state.delivery_ledger import DeliveryLedger
    from state.jarvis_state import default_tasks_path
    from state.task_reminder_use_cases import get_overdue_intentions
    from state.task_store import TaskStore

    system_queue = SystemEventQueue()
    pending_reminders: list = []
    # Last recovery brief spoken out-of-session — primed into SessionMemory
    # on the next voice session, then cleared. Domain content only.
    last_recovery_brief: list[str] = []
    lock_probe = SessionLockProbe()
    delayed_jobs = DelayedJobStore(DEFAULT_DELAYED_JOBS_PATH)
    delivery_ledger = DeliveryLedger(TASKS_DIR / "delivery_ledger.json")
    # Process-lifetime TaskStore for reconcile / pre-trigger reads.
    # Per-session JarvisState uses the same path (shared JSON).
    process_tasks = TaskStore(default_tasks_path())
    delayed_service = DelayedJobService(
        delayed_jobs,
        on_trigger=system_queue.put,
        task_store=process_tasks,
    )
    delayed_service.start()
    # Startup banner already printed by DelayedJobService.start()

    wake = load_wakeword_model()
    whisper = load_whisper(cfg)

    verifier = (
        load_verifier(cfg)
        if cfg.get("speaker_verification")
        else None
    )

    # Se carga UNA sola vez.
    router = IntentRouter()

    print("[jarvis] Ready.")
    print("[jarvis] Waiting for wake word...")
    print(f"[jarvis] UI: {ui.url}  (make ui)")

    def _store_recovery_brief(line: str) -> None:
        last_recovery_brief.clear()
        if line:
            last_recovery_brief.append(line)

    def deliver_out_of_session() -> int:
        """Handle fires outside a voice session (deliver or recover)."""
        user_name = cfg.get("user_name") or DEFAULT_USER_NAME
        speak_fn = lambda t: speak(
            t, enabled=tts_enabled(cfg, args.dry_run)
        )
        transcript = lambda role, text: bus.add_transcript(role, text)
        n = drain_system_events(
            system_queue,
            speak=speak_fn,
            add_transcript=transcript,
            probe=lock_probe,
            pending=pending_reminders,
            user_name=user_name,
            ledger=delivery_ledger,
            cfg=cfg,
        )
        # Unlock recovery: concrete overdue brief + stash for next session.
        process_tasks.reload()
        delayed_jobs.reload()
        overdue = get_overdue_intentions(process_tasks, delayed_jobs)
        n += offer_deferred_recovery(
            pending_reminders,
            speak=speak_fn,
            add_transcript=transcript,
            probe=lock_probe,
            user_name=user_name,
            overdue=overdue,
            on_spoken=_store_recovery_brief,
            ledger=delivery_ledger,
        )
        return n

    # ─────────────────────────────────────────
    # Main loop
    # ─────────────────────────────────────────

    try:
        while True:
            bus.set_state("idle")
            bus.set_session(False)

            kind, _score = wait_for_jarvis(
                wake,
                cfg["wake_threshold"],
                system_queue=system_queue,
                pending_reminders=pending_reminders,
                on_system_event=deliver_out_of_session,
            )
            if kind == "reminder":
                # Delivered outside a voice session; keep waiting.
                continue

            print("[jarvis] ✓ Session active")
            bus.set_session(True)
            bus.set_state("listening")

            # ─────────────────────────────────────
            # New session
            # ─────────────────────────────────────

            state = JarvisState.create(
                delayed_jobs=delayed_jobs,
                delivery_ledger=delivery_ledger,
            )
            state.bind_tools(
                delayed_job_service=delayed_service,
                timezone=cfg.get("calendar_timezone") or DEFAULT_TIMEZONE,
                cfg=cfg,
            )
            if last_recovery_brief:
                state.session.remember_assistant(last_recovery_brief[0])
                last_recovery_brief.clear()
            agent = Agent(cfg, state)
            session = AuthSession()
            last_activity = time.monotonic()

            def deliver_in_session() -> int:
                user_name = cfg.get("user_name") or DEFAULT_USER_NAME
                speak_fn = lambda t: speak(
                    t,
                    enabled=tts_enabled(cfg, args.dry_run),
                )
                transcript = lambda role, text: bus.add_transcript(
                    role, text
                )

                def on_spoken(line: str) -> None:
                    state.session.remember_assistant(line)

                n = drain_system_events(
                    system_queue,
                    speak=speak_fn,
                    add_transcript=transcript,
                    probe=lock_probe,
                    pending=pending_reminders,
                    user_name=user_name,
                    ledger=delivery_ledger,
                    cfg=cfg,
                )
                process_tasks.reload()
                delayed_jobs.reload()
                overdue = get_overdue_intentions(
                    process_tasks, delayed_jobs
                )
                n += offer_deferred_recovery(
                    pending_reminders,
                    speak=speak_fn,
                    add_transcript=transcript,
                    probe=lock_probe,
                    user_name=user_name,
                    overdue=overdue,
                    on_spoken=on_spoken,
                    ledger=delivery_ledger,
                )
                return n

            def _should_interrupt() -> bool:
                # Fresh FIRE events, or deferred deliveries once unlocked.
                if not system_queue.empty():
                    return True
                if pending_reminders and lock_probe.is_unlocked():
                    return True
                return False

            if tts_enabled(cfg, args.dry_run):
                message = greeting_message(cfg)
                bus.add_transcript("assistant", message)
                speak(message)

                greeted = True
            else:
                greeted = False

            time.sleep(0.15)

            # ─────────────────────────────────────
            # Session loop
            # ─────────────────────────────────────

            while True:
                deliver_in_session()

                remaining = SESSION_TIMEOUT - (
                    time.monotonic() - last_activity
                )
                if remaining <= 0:
                    result = "idle_timeout"
                else:
                    result, greeted = process_one_command(
                        cfg,
                        whisper,
                        verifier,
                        args.dry_run,
                        greeted,
                        agent,
                        state,
                        router,
                        session,
                        idle_timeout_seconds=remaining,
                        should_interrupt=_should_interrupt,
                    )

                if result == "system_event":
                    # Reminder arrived while listening — deliver and continue.
                    continue

                if result in ("goodbye", "idle_timeout"):
                    if result == "idle_timeout":
                        print("[jarvis] Idle timeout — goodbye.")
                        goodbye = TTS_MESSAGES["goodbye"]
                        bus.add_transcript("assistant", goodbye)
                        speak(
                            goodbye,
                            enabled=tts_enabled(
                                cfg,
                                args.dry_run,
                            ),
                        )

                    print("[jarvis] Sleeping...")

                    state.reset_session()
                    notice = state.pop_session_notice()
                    if notice:
                        bus.add_transcript("assistant", notice)
                        speak(
                            notice,
                            enabled=tts_enabled(
                                cfg,
                                args.dry_run,
                            ),
                        )
                    session.invalidate()
                    bus.set_session(False)

                    time.sleep(1.0)

                    break

                if result == 0 or result == 3:
                    last_activity = time.monotonic()

                time.sleep(0.10)

            # --once termina después de una sesión
            if args.once:
                return 0

            time.sleep(
                cfg["cooldown_seconds"]
            )
    finally:
        delayed_service.stop()
        spotify_poller.stop()
        ui.stop()


def main():
    parser = argparse.ArgumentParser(description="Jarvis: wake word + local command assistant for Ubuntu")
    parser.add_argument(
        "--profile",
        default=None,
        help="Profile id (also JARVIS_PROFILE; default: default)",
    )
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
    parser.add_argument(
        "--spotify-auth",
        action="store_true",
        help="conectar Spotify (OAuth)",
    )
    parser.add_argument(
        "--tv-pair",
        nargs="?",
        const="",
        default=None,
        metavar="HOST",
        help="emparejar Google TV (PIN en la tele; HOST opcional)",
    )
    args = parser.parse_args()
    apply_profile(args.profile)

    if args.calendar_auth:
        from tools.calendar import authenticate

        authenticate()
        return 0
    if args.spotify_auth:
        from tools.spotify import authenticate

        authenticate()
        return 0
    if args.tv_pair is not None:
        from tools.tv import pair

        pair(host=args.tv_pair or None)
        return 0
    if args.show_config:
        print(CONFIG_PATH)
        print(json.dumps(load_config(), indent=2))
        return 0
    if args.list_actions:
        for name, spec in COMMANDS.items():
            print(
                f"{name:12} -> {spec['summary']}"
            )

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