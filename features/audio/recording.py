import collections

import numpy as np
import sounddevice as sd
import webrtcvad

from config import SAMPLE_RATE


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

    return np.concatenate(
        chunks[speech_start_index:]
    )