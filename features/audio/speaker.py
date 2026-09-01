
import json
import time
import numpy as np

from config import VOICE_EMBEDDINGS, VOICE_PROFILE
from features.audio.audio import extract_embedding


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


def verify_current_speaker(
    cfg,
    verifier,
    wav_path,
):
    if not cfg.get("speaker_verification"):
        return True

    if verifier is None:
        return True

    profile = json.loads(
        VOICE_PROFILE.read_text()
    )

    threshold = speaker_accept_threshold(
        cfg,
        profile,
    )

    start = time.perf_counter()

    result = verify_speaker_profile(
        verifier,
        wav_path,
        threshold,
    )

    print(
        f"[timing] speaker="
        f"{(time.perf_counter() - start) * 1000:.1f}ms"
    )

    print(
        "[speaker] "
        f"score={result['score']:.3f} "
        f"threshold={result['threshold']:.3f} "
        f"mean={result['mean']:.3f} "
        f"range={result['min']:.3f}-{result['max']:.3f}"
    )

    return result["accepted"]