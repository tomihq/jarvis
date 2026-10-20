"""Sentence breaths in spoken audio, and the English Jarvis voice."""

from config import DEFAULT_TTS_VOICE, PIPER_VOICE_URLS
from features.audio.spoken_prefix import spoken_text
from features.audio.tts import _voice_download_base, join_spoken_pcm


def test_default_voice_is_english_jarvis():
    assert DEFAULT_TTS_VOICE == "en_GB-jarvis-medium"
    url = _voice_download_base(DEFAULT_TTS_VOICE)
    assert url is not None
    assert "/en/en_GB/jarvis/" in url
    assert url == PIPER_VOICE_URLS[DEFAULT_TTS_VOICE]


def test_gap_between_sentences_is_silence_outside_both_spans():
    first = b"\x01\x00" * 4
    second = b"\x02\x00" * 6
    pcm, spans = join_spoken_pcm(
        [(first, "Hello."), (second, "The afternoon is free.")],
        rate=100,
        pause_s=0.1,
    )
    assert spans[0].frame_start == 0
    assert spans[0].frame_end == 4
    assert spans[1].frame_start == 14
    assert spans[1].frame_end == 20
    assert len(pcm) // 2 == 20
    assert pcm[8:28] == bytes(20)

    # Cut during the breath: the first sentence was fully heard.
    assert spoken_text(spans, 10) == "Hello."
    assert spoken_text(spans, 14) == "Hello."
