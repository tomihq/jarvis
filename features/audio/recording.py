import numpy as np
import sounddevice as sd

from config import SAMPLE_RATE


def _rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(chunk ** 2)))


def normalize_audio(audio: np.ndarray, target_peak: float = 0.9) -> np.ndarray:
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-6:
        return audio
    return (audio * (target_peak / peak)).astype(np.float32)


def record_command_until_silence(
    max_seconds: float = 6.0,
    silence_seconds: float = 0.6,
    min_speech_seconds: float = 0.6,
    onset_seconds: float = 0.15,
    calibrate_seconds: float = 0.4,
    noise_multiplier: float = 4.0,
    pre_roll_seconds: float = 0.15,
) -> np.ndarray:
    """Record until the speaker finishes.

    Uses a threshold relative to ambient noise so low mic gain still works.
    """
    print("[command] Escuchando...")

    block_seconds = 0.05
    block_samples = int(SAMPLE_RATE * block_seconds)
    pre_roll_blocks = max(1, int(pre_roll_seconds / block_seconds))

    chunks = []
    speech_started = False
    speech_start_index = 0
    onset_time = 0.0
    speech_time = 0.0
    silence_time = 0.0
    total_time = 0.0

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=block_samples,
    ) as stream:
        noise_levels = []
        for _ in range(max(1, int(calibrate_seconds / block_seconds))):
            block, overflowed = stream.read(block_samples)
            if overflowed:
                print("[audio] ⚠ overflow")
            chunk = np.squeeze(block.copy())
            noise_levels.append(_rms(chunk))

        noise_floor = float(np.median(noise_levels)) if noise_levels else 0.0
        threshold = max(
            noise_floor * noise_multiplier,
            noise_floor + 0.004,
            0.006,
        )
        print(
            f"[audio] Umbral {threshold:.3f} "
            f"(ambiente {noise_floor:.3f})"
        )

        while total_time < max_seconds:
            block, overflowed = stream.read(block_samples)

            if overflowed:
                print("[audio] ⚠ overflow")

            chunk = np.squeeze(block.copy())
            chunks.append(chunk)

            rms = _rms(chunk)

            if rms >= threshold:
                onset_time += block_seconds
                silence_time = 0.0

                if not speech_started and onset_time >= onset_seconds:
                    speech_started = True
                    speech_start_index = max(
                        0,
                        len(chunks) - int(onset_seconds / block_seconds) - pre_roll_blocks,
                    )
                    print("[command] Voz detectada.")

                if speech_started:
                    speech_time += block_seconds
            else:
                onset_time = 0.0

                if speech_started:
                    silence_time += block_seconds

                    if (
                        speech_time >= min_speech_seconds
                        and silence_time >= silence_seconds
                    ):
                        print("[command] Fin de voz detectado.")
                        break

            total_time += block_seconds

    if not speech_started or not chunks:
        return np.array([], dtype=np.float32)

    return np.concatenate(chunks[speech_start_index:])
