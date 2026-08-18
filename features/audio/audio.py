import json

import numpy as np
from speechbrain.dataio.audio_io import sf

from config import (
    ENROLL_PHRASES,
    SAMPLE_RATE,
    VOICE_EMBEDDINGS,
    VOICE_PROFILE,
    VOICE_SAMPLES_DIR,
    ensure_dirs,
)
from features.audio.recording import normalize_audio, record_command_until_silence
from utils import calculate_profile_stats, print_enrollment_progress

MIN_EMBEDDING_SECONDS = 0.5
MIN_ENROLL_SECONDS = 1.0
MIN_ENROLL_RMS = 0.02
MIN_ENROLL_PEAK = 0.08


def has_minimum_audio(audio: np.ndarray) -> bool:
    return len(audio) >= int(SAMPLE_RATE * MIN_EMBEDDING_SECONDS)


def is_usable_speech(audio: np.ndarray) -> bool:
    if not has_minimum_audio(audio):
        return False

    rms = float(np.sqrt(np.mean(audio ** 2)))
    peak = float(np.max(np.abs(audio)))
    return rms >= MIN_ENROLL_RMS and peak >= MIN_ENROLL_PEAK

def extract_embedding(verifier, wav_path: str) -> np.ndarray:
    signal = verifier.load_audio(wav_path)

    if signal.numel() < int(SAMPLE_RATE * MIN_EMBEDDING_SECONDS):
        raise ValueError("Audio too short for speaker embedding")

    batch = signal.unsqueeze(0)

    embedding = verifier.encode_batch(batch)

    embedding = (
        embedding
        .squeeze()
        .detach()
        .cpu()
        .numpy()
        .astype(np.float32)
    )

    norm = np.linalg.norm(embedding)

    if norm > 0:
        embedding = embedding / norm

    return embedding

def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))

def enroll_voice_profile(
    verifier,
    samples_required: int = 8,
    seconds: float = 6.0,
):
    ensure_dirs()

    embeddings = []

    print()
    print("🤖 I need to learn your voice.")
    print("You'll speak several times so I can build a stable profile.")
    print()

    for index in range(samples_required):

        phrase = ENROLL_PHRASES[index % len(ENROLL_PHRASES)]

        print(f"Sample {index + 1}/{samples_required}")
        print(f'Say: "{phrase}"')
        print()

        while True:
            audio = record_command_until_silence(
                max_seconds=seconds,
                silence_seconds=0.7,
            )

            if is_usable_speech(audio):
                break

            print("✗ No se detectó voz clara. Hablá más cerca del micrófono.")
            print()

        audio = normalize_audio(audio)

        wav_path = VOICE_SAMPLES_DIR / f"{index + 1:03}.wav"

        sf.write(
            wav_path,
            audio,
            SAMPLE_RATE,
        )

        embedding = extract_embedding(
            verifier,
            str(wav_path),
        )

        embeddings.append(embedding)

        print_enrollment_progress(
            embeddings,
            samples_required,
        )

        print()

    if len(embeddings) < samples_required:
        raise SystemExit(
            "Not enough valid voice samples."
        )

    build_voice_profile(embeddings)

def build_voice_profile(embeddings):
    matrix = np.stack(embeddings)

    centroid = matrix.mean(axis=0)
    centroid /= np.linalg.norm(centroid)

    stats = calculate_profile_stats(embeddings)

    np.save(
        VOICE_EMBEDDINGS,
        matrix,
    )

    profile = {
        "version": 1,

        "samples": len(embeddings),

        "mean_similarity": stats["mean"],
        "std_similarity": stats["std"],
        "min_similarity": stats["min"],
        "max_similarity": stats["max"],

        # Leave room for real commands: shorter phrases, distance, room noise.
        "threshold": max(0.50, stats["min"] - 0.12),
    }

    VOICE_PROFILE.write_text(
        json.dumps(
            profile,
            indent=2,
        )
    )

    print()
    print("✓ Voice profile created")
    print()
    print(f"Samples:       {len(embeddings)}")
    print(f"Consistency:   {stats['mean']:.3f}")
    print(f"Min similarity:{stats['min']:.3f}")
    print(f"Std deviation: {stats['std']:.3f}")
    print(f"Threshold:     {profile['threshold']:.3f}")
    