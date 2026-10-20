"""English/Spanish choice for Whisper, without loading a model."""

from types import SimpleNamespace

from features.audio.stt_language import (
    is_english_only_model,
    language_for_transcription,
    normalize_language_setting,
    pick_spoken_language,
)
from jarvis import transcribe


def test_normalize_auto_and_pins():
    assert normalize_language_setting("auto") == "auto"
    assert normalize_language_setting("") == "auto"
    assert normalize_language_setting("en") == "en"
    assert normalize_language_setting("es-AR") == "es"


def test_english_only_model_cannot_switch():
    assert is_english_only_model("medium.en")
    assert not is_english_only_model("medium")
    assert (
        language_for_transcription(
            "auto",
            whisper_model="medium.en",
            detected="es",
            probs=[("es", 0.9), ("en", 0.05)],
        )
        == "en"
    )


def test_auto_picks_spanish_when_it_wins():
    assert pick_spoken_language([("fr", 0.5), ("es", 0.4), ("en", 0.1)]) == "es"
    assert (
        language_for_transcription(
            "auto",
            whisper_model="medium",
            detected="fr",
            probs=[("fr", 0.5), ("es", 0.4), ("en", 0.08)],
        )
        == "es"
    )


def test_auto_keeps_detected_english():
    assert (
        language_for_transcription(
            "auto",
            whisper_model="medium",
            detected="en",
            probs=[("en", 0.8), ("es", 0.1)],
        )
        == "en"
    )


def test_pinned_spanish_ignores_probs():
    assert (
        language_for_transcription(
            "es",
            whisper_model="medium",
            probs=[("en", 0.99)],
        )
        == "es"
    )


def test_transcribe_auto_redecodes_when_detection_is_not_bilingual():
    calls = []

    class FakeWhisper:
        def transcribe(self, path, **kwargs):
            calls.append(kwargs.get("language"))
            if kwargs.get("language") is None:
                info = SimpleNamespace(
                    language="fr",
                    all_language_probs=[("fr", 0.6), ("es", 0.3), ("en", 0.05)],
                )
                return [SimpleNamespace(text="bonjour")], info
            info = SimpleNamespace(language=kwargs.get("language"))
            return [SimpleNamespace(text="hola daniel")], info

    text = transcribe(
        FakeWhisper(),
        "clip.wav",
        "auto",
        whisper_model="medium",
    )
    assert calls == [None, "es"]
    assert text == "hola daniel"


def test_transcribe_auto_keeps_first_pass_when_spanish():
    calls = []

    class FakeWhisper:
        def transcribe(self, path, **kwargs):
            calls.append(kwargs.get("language"))
            info = SimpleNamespace(
                language="es",
                all_language_probs=[("es", 0.9), ("en", 0.05)],
            )
            return [SimpleNamespace(text="investigá esto")], info

    text = transcribe(
        FakeWhisper(),
        "clip.wav",
        "auto",
        whisper_model="medium",
    )
    assert calls == [None]
    assert text == "investigá esto"
