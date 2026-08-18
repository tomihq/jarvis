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