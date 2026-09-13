import math
import time
from collections.abc import Callable

import numpy as np
import sounddevice as sd
import webrtcvad

from config import SAMPLE_RATE
from features.audio.endpointing import looks_truncated, seems_complete


def _seconds_to_blocks(seconds: float, block_seconds: float) -> int:
    """Convert a duration to frame count without float accumulation drift."""
    if seconds <= 0:
        return 0
    return max(1, math.ceil(seconds / block_seconds))


def _rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(chunk ** 2)))


def _is_speech(vad: webrtcvad.Vad, chunk: np.ndarray) -> bool:
    """
    WebRTC VAD expects:
    - mono
    - signed 16-bit PCM
    - 10, 20 or 30 ms frames
    """

    pcm16 = np.clip(chunk, -1.0, 1.0)
    pcm16 = (pcm16 * 32767).astype(np.int16)

    return vad.is_speech(
        pcm16.tobytes(),
        SAMPLE_RATE,
    )


def normalize_audio(
    audio: np.ndarray,
    target_peak: float = 0.9,
) -> np.ndarray:
    peak = float(np.max(np.abs(audio)))

    if peak < 1e-6:
        return audio

    return (
        audio * (target_peak / peak)
    ).astype(np.float32)


def _speech_audio_from_chunks(
    chunks: list[np.ndarray],
    speech_start_index: int,
) -> np.ndarray:
    if not chunks:
        return np.array([], dtype=np.float32)
    return np.concatenate(chunks[speech_start_index:])


def record_command_until_silence(
    max_seconds: float = 8.0,
    silence_seconds: float = 1.0,
    min_speech_seconds: float = 0.4,
    onset_seconds: float = 0.12,
    pre_roll_seconds: float = 0.30,
    vad_mode: int = 2,
    minimum_rms: float = 0.006,
) -> np.ndarray:

    print("[command] Escuchando...")

    block_seconds = 0.03
    block_samples = int(SAMPLE_RATE * block_seconds)

    pre_roll_blocks = max(
        1,
        int(pre_roll_seconds / block_seconds),
    )

    vad = webrtcvad.Vad(vad_mode)

    chunks = []

    speech_started = False
    speech_start_index = 0

    onset_time = 0.0
    speech_time = 0.0
    silence_time = 0.0
    total_time = 0.0

    print(
        f"[audio] RMS mínimo {minimum_rms:.3f}"
    )

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_samples,
    ) as stream:

        while total_time < max_seconds:

            block, overflowed = stream.read(
                block_samples
            )

            if overflowed:
                print("[audio] ⚠ overflow")

            chunk = np.squeeze(
                block.copy()
            )

            chunks.append(chunk)

            rms = _rms(chunk)

            # ─────────────────────────────────────
            # Cheap energy gate
            # ─────────────────────────────────────

            has_energy = rms >= minimum_rms

            # ─────────────────────────────────────
            # Voice Activity Detection
            # ─────────────────────────────────────

            speech_frame = False

            if has_energy:
                try:
                    speech_frame = _is_speech(
                        vad,
                        chunk,
                    )
                except Exception as exc:
                    print(
                        f"[vad:error] {exc}"
                    )

            # ─────────────────────────────────────
            # Speech frame
            # ─────────────────────────────────────

            if speech_frame:

                onset_time += block_seconds
                silence_time = 0.0

                if (
                    not speech_started
                    and onset_time >= onset_seconds
                ):
                    speech_started = True

                    onset_blocks = int(
                        onset_seconds / block_seconds
                    )

                    speech_start_index = max(
                        0,
                        len(chunks)
                        - onset_blocks
                        - pre_roll_blocks,
                    )

                    print(
                        "[command] Voz detectada."
                    )

                if speech_started:
                    speech_time += block_seconds

            # ─────────────────────────────────────
            # Non-speech frame
            # ─────────────────────────────────────

            else:

                onset_time = 0.0

                if speech_started:
                    silence_time += block_seconds

                    if (
                        speech_time >= min_speech_seconds
                        and silence_time >= silence_seconds
                    ):
                        print(
                            "[command] Fin de voz detectado."
                        )
                        break

            total_time += block_seconds

    if not speech_started or not chunks:
        return np.array(
            [],
            dtype=np.float32,
        )

    return _speech_audio_from_chunks(
        chunks,
        speech_start_index,
    )


def record_command_adaptive(
    max_seconds: float = 8.0,
    soft_silence_seconds: float = 0.9,
    hard_silence_seconds: float = 2.2,
    min_speech_seconds: float = 0.4,
    onset_seconds: float = 0.12,
    pre_roll_seconds: float = 0.30,
    vad_mode: int = 2,
    minimum_rms: float = 0.006,
    transcribe_partial: Callable[[np.ndarray], str] | None = None,
) -> tuple[np.ndarray, str]:
    """
    Record until soft/hard silence endpointing.

    On soft silence, optionally run ``transcribe_partial`` on the accumulated
    buffer and end early when ``seems_complete`` is true.

    Hard silence ends the turn only when the partial looks complete (or Whisper
    returned empty). Incomplete / hesitant speech keeps listening until
    ``max_seconds``.

    Returns ``(audio, partial_text)``. ``partial_text`` may be empty.
    """

    print("[command] Escuchando...")

    block_seconds = 0.03
    block_samples = int(SAMPLE_RATE * block_seconds)

    soft_silence_seconds = max(0.0, float(soft_silence_seconds))
    hard_silence_seconds = max(
        soft_silence_seconds,
        float(hard_silence_seconds),
    )

    soft_silence_blocks = _seconds_to_blocks(
        soft_silence_seconds,
        block_seconds,
    )
    hard_silence_blocks = max(
        soft_silence_blocks,
        _seconds_to_blocks(hard_silence_seconds, block_seconds),
    )
    min_speech_blocks = _seconds_to_blocks(
        min_speech_seconds,
        block_seconds,
    )
    onset_blocks = _seconds_to_blocks(onset_seconds, block_seconds)
    pre_roll_blocks = _seconds_to_blocks(pre_roll_seconds, block_seconds)
    max_blocks = _seconds_to_blocks(max_seconds, block_seconds)

    vad = webrtcvad.Vad(vad_mode)

    chunks: list[np.ndarray] = []

    speech_started = False
    speech_start_index = 0

    onset_blocks_seen = 0
    speech_blocks = 0
    silence_blocks = 0
    total_blocks = 0

    soft_checked_this_silence = False
    hard_checked_this_silence = False
    partial_text = ""
    close_reason = "max_seconds"

    print(
        f"[audio] RMS mínimo {minimum_rms:.3f}"
    )
    print(
        f"[endpoint] soft={soft_silence_seconds:.2f}s "
        f"({soft_silence_blocks} blocks) "
        f"hard={hard_silence_seconds:.2f}s "
        f"({hard_silence_blocks} blocks)"
    )

    def _run_partial() -> str:
        nonlocal partial_text
        audio_so_far = _speech_audio_from_chunks(
            chunks,
            speech_start_index,
        )
        start = time.perf_counter()
        try:
            partial_text = (
                transcribe_partial(audio_so_far) or ""
            ).strip()
        except Exception as exc:
            print(f"[endpoint] partial whisper error: {exc}")
            partial_text = ""
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return elapsed_ms

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_samples,
    ) as stream:

        while total_blocks < max_blocks:

            block, overflowed = stream.read(
                block_samples
            )

            if overflowed:
                print("[audio] ⚠ overflow")

            chunk = np.squeeze(block.copy())
            chunks.append(chunk)

            rms = _rms(chunk)
            has_energy = rms >= minimum_rms

            speech_frame = False
            if has_energy:
                try:
                    speech_frame = _is_speech(vad, chunk)
                except Exception as exc:
                    print(f"[vad:error] {exc}")

            if speech_frame:
                onset_blocks_seen += 1
                silence_blocks = 0
                soft_checked_this_silence = False
                hard_checked_this_silence = False

                if (
                    not speech_started
                    and onset_blocks_seen >= onset_blocks
                ):
                    speech_started = True

                    speech_start_index = max(
                        0,
                        len(chunks)
                        - onset_blocks
                        - pre_roll_blocks,
                    )

                    print("[command] Voz detectada.")

                if speech_started:
                    speech_blocks += 1

            else:
                onset_blocks_seen = 0

                if speech_started:
                    silence_blocks += 1

                    if speech_blocks < min_speech_blocks:
                        total_blocks += 1
                        continue

                    if (
                        not soft_checked_this_silence
                        and silence_blocks >= soft_silence_blocks
                        and transcribe_partial is not None
                    ):
                        soft_checked_this_silence = True
                        elapsed_ms = _run_partial()
                        complete = seems_complete(partial_text)

                        print(
                            f"[endpoint] soft_gap "
                            f"partial={partial_text!r} "
                            f"complete={complete} "
                            f"whisper={elapsed_ms:.1f}ms"
                        )

                        if complete:
                            close_reason = "semantic"
                            print("[command] Fin de voz detectado.")
                            break

                    if silence_blocks >= hard_silence_blocks:
                        if (
                            not hard_checked_this_silence
                            and transcribe_partial is not None
                        ):
                            hard_checked_this_silence = True
                            if not soft_checked_this_silence:
                                elapsed_ms = _run_partial()
                                soft_checked_this_silence = True
                            else:
                                elapsed_ms = 0.0

                            complete = seems_complete(partial_text)
                            truncated = looks_truncated(partial_text)
                            print(
                                f"[endpoint] hard_gap "
                                f"partial={partial_text!r} "
                                f"complete={complete} "
                                f"truncated={truncated} "
                                f"whisper={elapsed_ms:.1f}ms"
                            )

                            # Hard close for finished speech (even chatty),
                            # or empty Whisper. Keep waiting if truncated.
                            if not truncated or not partial_text:
                                close_reason = "hard_silence"
                                print("[command] Fin de voz detectado.")
                                break

                            print(
                                "[endpoint] still incomplete — "
                                "waiting (max timeout only)"
                            )
                        elif transcribe_partial is None:
                            close_reason = "hard_silence"
                            print("[command] Fin de voz detectado.")
                            break

            total_blocks += 1

    if speech_started:
        print(f"[endpoint] close reason={close_reason}")

    if not speech_started or not chunks:
        return (
            np.array([], dtype=np.float32),
            "",
        )

    return (
        _speech_audio_from_chunks(chunks, speech_start_index),
        partial_text,
    )
