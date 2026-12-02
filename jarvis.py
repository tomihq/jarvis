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

from commands import COMMANDS, capabilities_speech, print_capabilities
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
from features.audio.tts import speak
from features.session.auth_session import AuthSession, SESSION_TIMEOUT
from features.ui.events import bus
from features.ui.server import UiServer
from state.jarvis_state import JarvisState

# Voice stack (sounddevice / openWakeWord / Whisper / SpeechBrain) is loaded
# lazily so chat-only installs can import and run this module without voice deps.
WakeWordModel = None
openwakeword = None
WhisperModel = None


def _ensure_voice_runtime_imports() -> None:
    """Import optional voice packages on first voice-path use."""
    global openwakeword, WakeWordModel, WhisperModel
    if WhisperModel is None:
        try:
            from faster_whisper import WhisperModel as _WhisperModel

            WhisperModel = _WhisperModel
        except Exception:
            WhisperModel = None
    if WakeWordModel is None:
        try:
            import openwakeword as _oww
            from openwakeword.model import Model as _WakeWordModel

            openwakeword = _oww
            WakeWordModel = _WakeWordModel
        except Exception:
            openwakeword = None
            WakeWordModel = None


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
    try:
        raw = json.loads(CONFIG_PATH.read_text())
    except (json.JSONDecodeError, OSError):
        raw = {}
    cfg = default_config()
    cfg.update(raw)
    if not (cfg.get("user_name") or "").strip():
        cfg["user_name"] = DEFAULT_USER_NAME
    if "models" not in cfg:
        from config import default_models_config

        cfg["models"] = default_models_config()
    # Migrate only when the on-disk file lacked a capabilities block
    # (do not treat default_config() seed as "already migrated").
    if "capabilities" not in raw:
        from jarvis_cli.setup.capabilities import migrate_capabilities_if_needed

        migrate_capabilities_if_needed(cfg)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")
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
    import sounddevice as sd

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
    import soundfile as sf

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


def _join_segments(segments) -> str:
    return " ".join(seg.text.strip() for seg in segments).strip()


def _stt_prompt(language: str) -> str:
    if language == "es":
        return (
            "Asistente Jarvis. El usuario habla español. "
            "Puede pedir acciones o conversar."
        )
    if language == "auto":
        return (
            "Jarvis voice assistant. The user speaks English or Spanish. "
            "Commands or normal conversation."
        )
    return command_prompt()


def transcribe(
    whisper,
    wav_path: str,
    language: str,
    *,
    whisper_model: str = "",
) -> str:
    """Transcribe one utterance. ``language=auto`` picks en or es."""
    from features.audio.stt_language import (
        AUTO,
        is_english_only_model,
        language_for_transcription,
        normalize_language_setting,
    )

    setting = normalize_language_setting(language)
    if is_english_only_model(whisper_model):
        if setting != "en":
            print(
                "[stt] modelo solo-inglés "
                f"({whisper_model}); no puede detectar español"
            )
        forced = "en"
        segments, _info = whisper.transcribe(
            wav_path,
            language=forced,
            beam_size=1,
            vad_filter=True,
            initial_prompt=_stt_prompt(forced),
            condition_on_previous_text=False,
        )
        return _join_segments(segments)

    if setting != AUTO:
        segments, _info = whisper.transcribe(
            wav_path,
            language=setting,
            beam_size=1,
            vad_filter=True,
            initial_prompt=_stt_prompt(setting),
            condition_on_previous_text=False,
        )
        return _join_segments(segments)

    segments, info = whisper.transcribe(
        wav_path,
        language=None,
        beam_size=1,
        vad_filter=True,
        initial_prompt=_stt_prompt(AUTO),
        condition_on_previous_text=False,
    )
    detected = getattr(info, "language", None)
    probs = getattr(info, "all_language_probs", None)
    chosen = language_for_transcription(
        AUTO,
        whisper_model=whisper_model,
        detected=detected,
        probs=list(probs) if probs else None,
    )
    detected_base = (detected or "").split("-")[0].lower()
    if chosen == detected_base or not detected_base:
        text = _join_segments(segments)
        print(f"[stt] language={chosen}")
        return text

    print(f"[stt] language={chosen} (retranscribe; detected {detected})")
    segments, _info = whisper.transcribe(
        wav_path,
        language=chosen,
        beam_size=1,
        vad_filter=True,
        initial_prompt=_stt_prompt(chosen),
        condition_on_previous_text=False,
    )
    return _join_segments(segments)


def transcribe_audio(
    whisper,
    audio: np.ndarray,
    language: str,
    *,
    whisper_model: str = "",
) -> str:
    if audio is None or len(audio) == 0:
        return ""

    wav = write_temp_wav(audio)
    try:
        return transcribe(
            whisper, wav, language, whisper_model=whisper_model
        )
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass





def load_wakeword_model():
    _ensure_voice_runtime_imports()
    if openwakeword is None or WakeWordModel is None:
        raise SystemExit(
            "openwakeword no está instalado. Run: jarvis config voice"
        )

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


def wait_for_text_session(
    *,
    system_queue=None,
    pending_reminders=None,
    on_system_event=None,
    should_open_session=None,
):
    """Idle wait when MODE=TEXT — no mic; open session on HUD type."""
    print("[wake] TEXT mode — type in the HUD (no wake word). Ctrl+C to exit.")
    lock_check_frames = 0
    while True:
        if should_open_session is not None and should_open_session():
            return "text", None
        if on_system_event is not None:
            has_queued = system_queue is not None and not system_queue.empty()
            has_pending = bool(pending_reminders)
            lock_check_frames += 1
            due_pending_check = has_pending and lock_check_frames >= 10
            if due_pending_check:
                lock_check_frames = 0
            if has_queued or due_pending_check:
                delivered = on_system_event()
                if delivered:
                    return "reminder", None
        time.sleep(0.1)


def wait_for_jarvis(
    wake_model,
    threshold: float,
    *,
    system_queue=None,
    pending_reminders=None,
    on_system_event=None,
    should_open_session=None,
):
    """Block until wake word, HUD text session, or system reminder.

    Returns ("wake", score), ("text", None), or ("reminder", None).
    """
    import sounddevice as sd

    print(
        "[wake] Esperando "
        "'Hey Jarvis' / 'Jarvis' (o texto en el HUD)... "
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
            if should_open_session is not None and should_open_session():
                return "text", None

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
    _ensure_voice_runtime_imports()
    if WhisperModel is None:
        raise SystemExit(
            "faster-whisper no está instalado. Run: jarvis config voice"
        )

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
    from features.audio.config import load_speaker_model

    if not VOICE_EMBEDDINGS.exists():
        raise SystemExit(
            "\n🤖 I don't know who you are yet.\n"
            "Configure your voice first:\n\n"
            "    make voice\n"
            "    # or: jarvis config voice\n"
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
    from features.audio.audio import has_minimum_audio
    from features.audio.recording import (
        normalize_audio,
        record_command_adaptive,
        record_command_until_silence,
    )
    from features.audio.speaker import verify_current_speaker

    bus.set_state("listening")

    partial_text = ""
    interrupted = False
    if cfg.get("endpointing_enabled", True):
        def _partial(audio_buf: np.ndarray) -> str:
            return transcribe_audio(
                whisper,
                normalize_audio(audio_buf),
                cfg["language"],
                whisper_model=cfg.get("whisper_model") or "",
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
                whisper_model=cfg.get("whisper_model") or "",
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

        # Exclusive core only while processing — not while mic listened.
        from features.session.input_channel import channel as input_channel

        if not input_channel.try_begin_turn("voice"):
            print("[jarvis] voice utterance dropped — text owns the turn")
            bus.set_state("listening")
            return "system_event", greeted
        bus.set_input(input_channel.snapshot())

        try:
            # Speaker gate before the shared text turn (keyboard skips this).
            voice_verified = False
            if not is_goodbye(text) and not session.is_authenticated():
                if not verify_current_speaker(cfg, verifier, wav):
                    reject_unrecognized_voice(cfg, dry_run)
                    return 3, greeted
                session.refresh()
                voice_verified = True

            from features.session.text_turn import handle_user_text

            def _allow_dangerous(action: str) -> bool:
                if voice_verified:
                    return True
                print(
                    f"[speaker] Re-checking voice for dangerous action "
                    f"'{action}'"
                )
                if not verify_current_speaker(cfg, verifier, wav):
                    reject_unrecognized_voice(cfg, dry_run)
                    return False
                return True

            return handle_user_text(
                text,
                cfg=cfg,
                agent=agent,
                state=state,
                router=router,
                dry_run=dry_run,
                speak_enabled=tts_enabled(cfg, dry_run),
                stream=True,
                greeted=greeted,
                execute_action=execute_action,
                allow_dangerous=_allow_dangerous,
            )
        finally:
            input_channel.end_turn()
            from state.turn_gate import turn_gate

            queued = turn_gate.pop_queued()
            if queued:
                input_channel.submit_text(queued)
            bus.set_input(input_channel.snapshot())

    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass

def run(args):
    from config import PROFILE_ID

    cfg = load_config()

    # ─────────────────────────────────────────
    # Application startup
    # ─────────────────────────────────────────

    ui = UiServer(profile_id=PROFILE_ID)
    ui.mark_starting("Starting local services")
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

    # Capability gate — localized to runtime initialization only.
    from jarvis_cli.setup.capabilities import voice_enabled
    from features.session.input_channel import channel
    from features.session.text_turn import handle_user_text

    voice_on = voice_enabled()
    wake = None
    whisper = None
    verifier = None
    if voice_on:
        ui.mark_starting("Loading wake word detection")
        wake = load_wakeword_model()
        ui.mark_starting("Loading speech recognition")
        whisper = load_whisper(cfg)
        if cfg.get("speaker_verification"):
            ui.mark_starting("Loading speaker verification")
        verifier = (
            load_verifier(cfg)
            if cfg.get("speaker_verification")
            else None
        )
    else:
        # Existing text path; do not load voice resources.
        channel.set_mode("text")

    # Se carga UNA sola vez.
    ui.mark_starting("Loading the intent model (may download on first launch)")
    router = IntentRouter()

    def publish_input() -> None:
        bus.set_input(channel.snapshot())

    publish_input()
    print("[jarvis] Ready.")
    ui.mark_ready()
    if voice_on:
        print("[jarvis] Waiting for wake word or HUD text...")
        print(
            f"[jarvis] UI: {ui.url}  (make ui) · MODE toggle: VOICE/TEXT/BOTH"
        )
    else:
        print("[jarvis] Chat mode — voice resources not loaded.")
        print(f"[jarvis] UI: {ui.url}  (make ui) · make chat")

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
            publish_input()

            def _should_open_from_text() -> bool:
                if not channel.allows_text():
                    return False
                if channel.consume_session_request():
                    return True
                return channel.has_text()

            # wake is loaded only when voice capability is enabled (init gate).
            if wake is not None and channel.allows_voice():
                kind, _score = wait_for_jarvis(
                    wake,
                    cfg["wake_threshold"],
                    system_queue=system_queue,
                    pending_reminders=pending_reminders,
                    on_system_event=deliver_out_of_session,
                    should_open_session=_should_open_from_text,
                )
            else:
                kind, _score = wait_for_text_session(
                    system_queue=system_queue,
                    pending_reminders=pending_reminders,
                    on_system_event=deliver_out_of_session,
                    should_open_session=_should_open_from_text,
                )
            if kind == "reminder":
                # Delivered outside a voice session; keep waiting.
                continue

            opened_by_text = kind == "text"
            print(
                "[jarvis] ✓ Session active"
                + (" (text)" if opened_by_text else "")
            )
            bus.set_session(True)
            bus.set_state("listening")
            publish_input()
            if opened_by_text:
                bus.activity("Session open — reading your message…")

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
            # Keyboard / HUD text is trusted on this local machine.
            if opened_by_text:
                session.refresh()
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
                # Fresh FIRE events, deferred deliveries, or HUD text
                # waiting — never overlap voice capture with a text turn.
                if not system_queue.empty():
                    return True
                if pending_reminders and lock_probe.is_unlocked():
                    return True
                if channel.allows_text() and channel.has_text():
                    return True
                return False

            if opened_by_text:
                # Silent open — typing is the "a escondidas" channel.
                greeted = False
            elif tts_enabled(cfg, args.dry_run):
                message = greeting_message(cfg)
                bus.add_transcript("assistant", message)
                speak(message)
                greeted = True
            else:
                greeted = False

            time.sleep(0.15)

            # ─────────────────────────────────────
            # Session loop — exclusive turns only
            # ─────────────────────────────────────

            while True:
                deliver_in_session()
                publish_input()

                remaining = SESSION_TIMEOUT - (
                    time.monotonic() - last_activity
                )
                if remaining <= 0:
                    result = "idle_timeout"
                elif channel.allows_text() and channel.has_text():
                    line = channel.pop_text()
                    if not line:
                        continue
                    if not channel.try_begin_turn("text"):
                        # Race: voice holds the turn — put back.
                        channel.submit_text(line)
                        time.sleep(0.05)
                        continue
                    publish_input()
                    try:
                        bus.add_transcript("user", line)
                        print(f"[{user_name(cfg)}] (text) '{line}'")
                        result, greeted = handle_user_text(
                            line,
                            cfg=cfg,
                            agent=agent,
                            state=state,
                            router=router,
                            dry_run=args.dry_run,
                            speak_enabled=False,
                            stream=True,
                            greeted=greeted,
                            execute_action=execute_action,
                            allow_dangerous=None,
                        )
                    finally:
                        channel.end_turn()
                        from state.turn_gate import turn_gate

                        queued = turn_gate.pop_queued()
                        if queued:
                            channel.submit_text(queued)
                        publish_input()
                elif channel.allows_voice():
                    # Do NOT hold the turn lock while the mic is idle-
                    # listening — that made every typed reply look "busy".
                    # Lock is taken inside process_one_command only after
                    # STT yields an utterance (see try_begin_turn("voice")).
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
                    publish_input()
                else:
                    # TEXT-only: wait for the next HUD line (or idle out).
                    line = channel.pop_text(timeout=min(0.5, max(0.05, remaining)))
                    if line is None:
                        if remaining <= 0.5:
                            result = "idle_timeout"
                        else:
                            continue
                    else:
                        # Re-queue and let the text branch handle it.
                        channel.submit_text(line)
                        continue

                if result == "system_event":
                    # Reminder or pending HUD text — deliver / type next.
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
                    publish_input()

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
        from features.audio.audio import enroll_voice_profile
        from features.audio.config import load_speaker_model

        verifier = load_speaker_model()
        enroll_voice_profile(
            verifier,
            samples_required=8,
            seconds=args.seconds,
        )

        return 0
    return run(args)


def is_greeting(text: str) -> bool:
    from features.session.text_turn import is_greeting as _is_greeting

    return _is_greeting(text)


def is_goodbye(text: str) -> bool:
    from features.session.text_turn import is_goodbye as _is_goodbye

    return _is_goodbye(text)


if __name__ == "__main__":
    raise SystemExit(main())
