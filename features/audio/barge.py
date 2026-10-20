"""Voice barge-in: mode, ducking, and the mic pre-roll.

Auto mode only cuts on sustained speech. Push-to-interrupt ignores the
mic until the user presses. Echo cancel is the system source when PipeWire
already exposes one; Jarvis does not load the module itself.

Speech frames come from Silero when that model is already on disk, and
from the same WebRTC VAD the microphone already uses otherwise.
"""

from __future__ import annotations

import collections
import shutil
import subprocess

from state import barge_config as cfg
from state.turn_gate import turn_gate

_mode: str | None = None
_gain = 1.0


def echo_cancel_available() -> bool:
    pactl = shutil.which("pactl")
    if not pactl:
        return False
    try:
        proc = subprocess.run(
            [pactl, "list", "short", "sources"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "echo-cancel" in (proc.stdout or "")


def current_mode() -> str:
    global _mode
    if _mode is None:
        # The mic stays open while Jarvis talks. Echo cancel, when the
        # system already has it, keeps his own voice from counting.
        _mode = "auto"
    return _mode


def loud_enough(rms: float, *, aec: bool) -> bool:
    floor = cfg.BARGE_RMS_MIN_AEC if aec else cfg.BARGE_RMS_MIN
    return rms >= floor


def set_mode(mode: str) -> str:
    global _mode
    cleaned = (mode or "").strip().lower()
    if cleaned not in cfg.INTERRUPT_MODES:
        raise ValueError(f"invalid interrupt mode: {mode!r}")
    _mode = cleaned
    return _mode


def output_gain() -> float:
    return _gain


def set_output_gain(value: float) -> None:
    global _gain
    _gain = max(0.0, min(1.0, value))


def poll_push_key() -> bool:
    """Ctrl+X or Ctrl+S on the terminal cuts playback. A quiet mic does not."""
    import os
    import select
    import sys

    if current_mode() == "off" or not sys.stdin.isatty():
        return False
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
    except (OSError, ValueError):
        return False
    if not ready:
        return False
    try:
        pressed = os.read(sys.stdin.fileno(), 8)
    except OSError:
        return False
    if b"\x18" in pressed or b"\x13" in pressed:
        return push_interrupt()
    return False


def push_interrupt() -> bool:
    """Explicit cut. Off mode ignores the press. Idle is a no-op."""
    if current_mode() == "off":
        return False
    return turn_gate.request_stop()


class BargeEar:
    """Cut when the mic rises above the speaker and stays there.

    A steady recording of Jarvis's own voice sits on the baseline and
    does not count. The person at the microphone is a jump on top of it.
    """

    def __init__(self) -> None:
        self.baseline: float | None = None
        self.speech_ms = 0
        self.ducking = False

    def feed(self, rms: float, *, vad: bool, dt_ms: int) -> str:
        global _gain
        if self.baseline is None:
            self.baseline = max(rms, 1e-4)
            return "none"
        floor = max(cfg.BARGE_RMS_MIN_AEC, self.baseline * 1.5)
        hot = rms >= floor and (vad or rms >= self.baseline * 2.2)
        if hot:
            self.speech_ms += dt_ms
            if self.speech_ms >= cfg.VAD_SUSTAINED_MS:
                return "cut"
            if self.speech_ms >= cfg.DUCK_AFTER_MS:
                self.ducking = True
                _gain = cfg.DUCK_LEVEL
                return "duck"
            return "none"
        self.speech_ms = max(0, self.speech_ms - dt_ms)
        self.baseline = (0.92 * self.baseline) + (0.08 * max(rms, 0.0))
        if self.ducking and self.speech_ms == 0:
            self.ducking = False
            _gain = 1.0
            return "restore"
        return "none"


class DuckTracker:
    """Lower the voice on a hint, cut only after sustained speech."""

    def __init__(self) -> None:
        self.possible_ms = 0
        self.speech_ms = 0
        self.ducking = False
        self.restore_ms = 0

    def feed(self, *, speech: bool, dt_ms: int, mode: str) -> str:
        global _gain
        if mode in {"off", "push-to-interrupt"}:
            return "none"
        if speech:
            self.restore_ms = 0
            self.possible_ms += dt_ms
            self.speech_ms += dt_ms
            if self.speech_ms >= cfg.VAD_SUSTAINED_MS:
                return "cut"
            if self.possible_ms >= cfg.DUCK_AFTER_MS:
                self.ducking = True
                _gain = cfg.DUCK_LEVEL
                return "duck"
            return "none"
        if self.ducking:
            self.restore_ms += dt_ms
            if self.restore_ms >= cfg.DUCK_RESTORE_MS:
                self.ducking = False
                self.possible_ms = 0
                self.speech_ms = 0
                self.restore_ms = 0
                _gain = 1.0
                return "restore"
        else:
            self.possible_ms = 0
            self.speech_ms = 0
        return "none"


_pending_preroll: list[int] | None = None
_listen_lock = __import__("threading").Lock()
_listen_stop = None
_listen_thread = None


def begin_listening() -> bool:
    """Open the mic for this turn. A second caller leaves the first one running."""
    import threading

    global _listen_stop, _listen_thread
    if current_mode() != "auto":
        return False
    with _listen_lock:
        if _listen_stop is not None:
            return False
        stop = threading.Event()
        thread = threading.Thread(
            target=monitor_while_speaking,
            args=(stop,),
            daemon=True,
        )
        _listen_stop = stop
        _listen_thread = thread
        thread.start()
        return True


def end_listening() -> None:
    global _listen_stop, _listen_thread
    with _listen_lock:
        stop = _listen_stop
        thread = _listen_thread
        _listen_stop = None
        _listen_thread = None
    if stop is not None:
        stop.set()
    if thread is not None:
        thread.join(timeout=0.6)


def stash_preroll(samples: list[int]) -> None:
    global _pending_preroll
    _pending_preroll = list(samples)


def take_preroll() -> list[int] | None:
    global _pending_preroll
    samples = _pending_preroll
    _pending_preroll = None
    return samples


def monitor_while_speaking(stop) -> None:
    """Keep the mic open while Jarvis talks. Off and push-to-interrupt do not.

    The capture runs in a callback. A blocking read next to the speaker
    callback never delivers samples, so the mic looked open and heard nothing.
    """
    import queue
    import sys
    import time

    if current_mode() != "auto":
        return
    try:
        import numpy as np
        import sounddevice as sd
        import webrtcvad
    except Exception as exc:
        print(f"[barge] mic unavailable: {exc}", file=sys.stderr)
        return
    from config import SAMPLE_RATE

    aec = echo_cancel_available()
    vad = webrtcvad.Vad(2)
    ear = BargeEar()
    roll = Preroll(SAMPLE_RATE)
    frame = int(SAMPLE_RATE * 0.03)
    incoming: queue.Queue = queue.Queue(maxsize=64)
    vad_broken = False

    def _capture(indata, _frames, _time_info, _status) -> None:
        try:
            incoming.put_nowait(np.array(indata[:, 0], dtype=np.float32, copy=True))
        except queue.Full:
            pass

    try:
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=frame,
            callback=_capture,
        )
        stream.start()
    except Exception as exc:
        print(f"[barge] mic didn't open: {exc}", file=sys.stderr)
        return
    print("[barge] listening")
    peak = 0.0
    logged = time.monotonic()
    try:
        while not stop.is_set() and not turn_gate.cancelled:
            try:
                audio = incoming.get(timeout=0.05)
            except queue.Empty:
                continue
            pcm16 = np.clip(audio, -1.0, 1.0)
            pcm16 = (pcm16 * 32767.0).astype(np.int16)
            roll.push(int(sample) for sample in pcm16)
            rms = float(np.sqrt(np.mean(audio * audio))) if audio.size else 0.0
            peak = max(peak, rms)
            is_speech = False
            window = pcm16[-frame:] if pcm16.size >= frame else pcm16
            if window.size == frame and not vad_broken:
                try:
                    is_speech = bool(
                        vad.is_speech(window.tobytes(), SAMPLE_RATE)
                    )
                except Exception as exc:
                    vad_broken = True
                    print(f"[barge] vad skipped: {exc}", file=sys.stderr)
            action = ear.feed(rms, vad=is_speech, dt_ms=30)
            now = time.monotonic()
            if now - logged >= 1.0:
                base = ear.baseline if ear.baseline is not None else 0.0
                print(
                    f"[barge] level peak={peak:.3f} base={base:.3f}"
                )
                peak = 0.0
                logged = now
            if action == "cut":
                print("[barge] cut — you started talking")
                stash_preroll(roll.snapshot(aec=aec))
                stopped = turn_gate.request_stop()
                if not stopped:
                    print(
                        f"[barge] stop ignored, phase={turn_gate.phase}",
                        file=sys.stderr,
                    )
                return
    finally:
        set_output_gain(1.0)
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass


class Preroll:
    """A short ring of mic audio so the first word of a cut is kept."""

    def __init__(self, rate: int, *, ms: int = cfg.PREROLL_MS) -> None:
        self.rate = rate
        self.capacity = max(1, int(rate * ms / 1000))
        self._samples: collections.deque[int] = collections.deque(
            maxlen=self.capacity
        )

    def push(self, samples: list[int]) -> None:
        self._samples.extend(samples)

    def snapshot(self, *, aec: bool) -> list[int]:
        data = list(self._samples)
        if aec:
            return data
        trim = int(self.rate * cfg.PREROLL_TRIM_NO_AEC_MS / 1000)
        if trim <= 0:
            return data
        return data[trim:]
