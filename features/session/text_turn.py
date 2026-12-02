"""Shared post-input turn: keyboard and voice use the same path.

Only the input source differs (STT vs stdin). TTS is a delivery option,
not a separate agent.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agents.agent import Agent
from agents.intent_router import IntentRouter
from agents.llm_client import ModelCredentialsError
from commands import COMMANDS, capabilities_speech
from config import (
    DEFAULT_USER_NAME,
    GREETING_PHRASES,
    RESPONSES,
    TTS_MESSAGES,
)
from features.audio.tts import speak
from features.ui.events import bus
from state.jarvis_state import JarvisState

# Return codes mirror process_one_command.
AllowDangerous = Callable[[str], bool]
ExecuteAction = Callable[[str, bool], int]


def user_name(cfg: dict) -> str:
    return cfg.get("user_name") or DEFAULT_USER_NAME


def greeting_message(cfg: dict) -> str:
    return TTS_MESSAGES["greeting"].format(name=user_name(cfg))


def normalize(text: str) -> str:
    return " ".join((text or "").lower().split())


def is_greeting(text: str) -> bool:
    """True only for short wake/hello lines — not chat like 'how are you bro?'."""
    norm = normalize(text).strip(" !.?")
    if not norm:
        return False
    for phrase in GREETING_PHRASES:
        if norm == phrase or norm == f"{phrase} jarvis":
            return True
        if norm.startswith(phrase + " "):
            rest = norm[len(phrase) :].strip()
            # Allow only an optional name tag, not a real question.
            if rest in {"jarvis", "there"}:
                return True
    return False


def is_goodbye(text: str) -> bool:
    lowered = (text or "").lower().strip()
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
    return any(phrase in lowered for phrase in goodbye_phrases)


def action_requires_admin_voice(action: str) -> bool:
    return bool(COMMANDS[action].get("dangerous"))


def _mirror_terminal(text: str, *, speak_enabled: bool) -> None:
    """Keyboard channel: echo assistant text (voice uses Piper instead)."""
    if speak_enabled or not text:
        return
    print(text, flush=True)


def _deliver_assistant(
    text: str,
    *,
    speak_enabled: bool,
    stream_id: int | None = None,
    already_mirrored: bool = False,
) -> None:
    if stream_id is not None:
        bus.finalize_transcript_stream(stream_id, text)
    else:
        bus.add_transcript("assistant", text)
    if speak_enabled:
        speak(text, enabled=True)
        from features.audio import tts as tts_mod

        heard = (tts_mod.last_spoken_text or "").strip()
        if heard != (text or "").strip():
            if stream_id is not None:
                bus.truncate_transcript_stream(stream_id, heard)
            return heard
    elif not already_mirrored:
        _mirror_terminal(text, speak_enabled=False)
    return None


def handle_user_text(
    text: str,
    *,
    cfg: dict,
    agent: Agent,
    state: JarvisState,
    router: IntentRouter,
    dry_run: bool = False,
    speak_enabled: bool = False,
    stream: bool = False,
    greeted: bool = False,
    execute_action: ExecuteAction | None = None,
    allow_dangerous: AllowDangerous | None = None,
) -> tuple[Any, bool]:
    """Run one user utterance through router / agent.

    ``speak_enabled``: Piper out (voice session). Keyboard chat keeps
    this False — same feed, no speech.

    ``stream``: token deltas to the DIALOGUE // FEED (and caller may
    also print them). Final grounded text replaces the stream.

    ``allow_dangerous``: if None, dangerous intent-router actions are
    allowed (local keyboard trust). Voice passes a gate that may deny.
    """
    text = (text or "").strip()
    if not text:
        bus.set_state("listening")
        return 2, greeted

    if is_goodbye(text):
        goodbye = TTS_MESSAGES["goodbye"]
        _deliver_assistant(goodbye, speak_enabled=speak_enabled)
        return "goodbye", greeted

    if is_greeting(text):
        message = (
            TTS_MESSAGES["follow_up"] if greeted else greeting_message(cfg)
        )
        _deliver_assistant(message, speak_enabled=speak_enabled)
        bus.set_state("listening")
        return 0, True

    action = router.detect(text)
    if action is not None:
        print(f"[intent] {action} (semantic router)")
        if action_requires_admin_voice(action):
            gate = allow_dangerous or (lambda _a: True)
            if not gate(action):
                bus.set_state("listening")
                return 3, greeted

        if execute_action is None:
            bus.set_state("listening")
            return 2, greeted

        result = execute_action(action, dry_run)
        state.session.remember_action(action=action, success=result == 0)

        if result == 0:
            if COMMANDS[action].get("info_only"):
                response = capabilities_speech()
            else:
                response = RESPONSES.get(action, "Done.")
        else:
            response = TTS_MESSAGES["action_failed"]

        if not dry_run:
            _deliver_assistant(response, speak_enabled=speak_enabled)

        bus.set_state("listening")
        return result, greeted

    print("[agent] No local action detected. Sending to conversational agent.")
    if dry_run:
        print(f"[dry-run] Would send to agent: {text!r}")
        bus.set_state("listening")
        return 0, greeted

    bus.set_state("thinking")
    bus.activity("Thinking…")
    stream_id: int | None = None
    printed = False

    def on_delta(delta: str) -> None:
        nonlocal stream_id, printed
        if not delta:
            return
        if stream and stream_id is None:
            stream_id = bus.begin_transcript_stream("assistant")
            bus.set_state("speaking")
        if stream_id is not None:
            bus.append_transcript_stream(stream_id, delta)
        # Terminal mirror for keyboard chat (same tokens as the feed).
        if not speak_enabled:
            print(delta, end="", flush=True)
            printed = True

    def on_clear_stream() -> None:
        nonlocal stream_id, printed
        if printed:
            print(flush=True)
            printed = False
        if stream_id is not None:
            bus.abandon_transcript_stream(stream_id)
            stream_id = None
        bus.set_state("thinking")

    from features.audio.barge import begin_listening, end_listening

    listening = begin_listening() if speak_enabled else False
    try:
        response = agent.ask(
            text,
            on_delta=on_delta if stream else None,
            on_clear_stream=on_clear_stream if stream else None,
        )
    except Exception as exc:
        print(f"[agent:error] {exc}")
        on_clear_stream()
        fallback = (
            str(exc)
            if isinstance(exc, ModelCredentialsError)
            else "I couldn't process that request."
        )
        _deliver_assistant(
            fallback, speak_enabled=speak_enabled, stream_id=None
        )
        bus.set_state("listening")
        if listening:
            end_listening()
        return 2, greeted

    if printed:
        print(flush=True)

    if not response:
        print("[agent] Empty response.")
        on_clear_stream()
        unknown = TTS_MESSAGES["command_unknown"]
        _deliver_assistant(
            unknown, speak_enabled=speak_enabled, stream_id=None
        )
        bus.set_state("listening")
        if listening:
            end_listening()
        return 2, greeted

    # A cut during generation already kept the shown prefix. Don't speak it.
    voice = speak_enabled and not state.session.has_interrupt_line()
    heard = _deliver_assistant(
        response,
        speak_enabled=voice,
        stream_id=stream_id if stream else None,
        already_mirrored=printed,
    )
    if heard is not None:
        state.session.interrupt_last_assistant(heard)
    if listening:
        end_listening()
    bus.set_state("listening")
    return 0, greeted
