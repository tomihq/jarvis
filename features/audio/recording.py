import numpy as np
import sounddevice as sd

from config import SAMPLE_RATE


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
