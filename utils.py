import numpy as np


def calculate_profile_stats(embeddings):
    matrix = np.stack(embeddings)

    centroid = matrix.mean(axis=0)

    centroid /= np.linalg.norm(centroid)

    similarities = matrix @ centroid

    return {
        "mean": float(similarities.mean()),
        "std": float(similarities.std()),
        "min": float(similarities.min()),
        "max": float(similarities.max()),
    }


def progress_bar(current: int, total: int, width: int = 20) -> str:
    ratio = current / total

    filled = int(width * ratio)

    return (
        "["
        + "█" * filled
        + "░" * (width - filled)
        + "]"
    )

def print_enrollment_progress(embeddings, total):
    current = len(embeddings)

    bar = progress_bar(current, total)

    print(
        f"{bar} "
        f"{current}/{total}"
    )

    if current < 2:
        print("Profile consistency: collecting data...")
        return

    stats = calculate_profile_stats(embeddings)

    print(
        f"Consistency: {stats['mean']:.3f} "
        f"(min={stats['min']:.3f}, std={stats['std']:.3f})"
    )