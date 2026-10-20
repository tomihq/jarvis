"""Pick English or Spanish for each Whisper turn.

Pinned ``language`` (``en`` or ``es``) is honored. ``auto`` (or anything
else) chooses between those two from Whisper's language probabilities.
English-only weights (``*.en``) cannot hear Spanish, so they stay on ``en``.
"""

from __future__ import annotations

SPOKEN_LANGUAGES = ("en", "es")
AUTO = "auto"


def is_english_only_model(model_name: str | None) -> bool:
    name = (model_name or "").strip().lower()
    return name.endswith(".en")


def normalize_language_setting(language: str | None) -> str:
    code = (language or AUTO).strip().lower().replace("_", "-")
    if code in {"en", "en-us", "english"}:
        return "en"
    if code in {"es", "es-ar", "es-es", "spanish", "español"}:
        return "es"
    return AUTO


def pick_spoken_language(
    probs: list[tuple[str, float]] | None,
    *,
    fallback: str = "en",
) -> str:
    """Highest probability among en/es. Empty scores use fallback."""
    scores = {code: 0.0 for code in SPOKEN_LANGUAGES}
    for code, prob in probs or []:
        base = (code or "").strip().lower().split("-")[0]
        if base in scores:
            try:
                scores[base] = max(scores[base], float(prob))
            except (TypeError, ValueError):
                continue
    if scores["en"] == 0.0 and scores["es"] == 0.0:
        return fallback if fallback in SPOKEN_LANGUAGES else "en"
    if scores["es"] > scores["en"]:
        return "es"
    if scores["en"] > scores["es"]:
        return "en"
    return fallback if fallback in SPOKEN_LANGUAGES else "en"


def language_for_transcription(
    language_setting: str | None,
    *,
    whisper_model: str | None = None,
    detected: str | None = None,
    probs: list[tuple[str, float]] | None = None,
) -> str:
    """Resolve the language code passed to Whisper.transcribe."""
    if is_english_only_model(whisper_model):
        return "en"
    setting = normalize_language_setting(language_setting)
    if setting in SPOKEN_LANGUAGES:
        return setting
    if probs:
        return pick_spoken_language(probs)
    detected_code = (detected or "").strip().lower().split("-")[0]
    if detected_code in SPOKEN_LANGUAGES:
        return detected_code
    return "en"
