"""Markdown / TTS plain-text stripping."""

from features.audio.tts import sanitize_for_tts
from features.plain_text import plain_title, strip_markdown
from state.jarvis_state import JarvisState
from tools import task_tools


def test_playback_samples_stay_inside_full_scale():
    import numpy as np

    from features.audio.tts import pcm16_to_float

    pcm = np.array([0, 32767, -32768, 16000], dtype=np.int16).tobytes()
    out = pcm16_to_float(pcm)
    assert float(out.max()) <= 1.0
    assert float(out.min()) >= -1.0
    assert abs(float(out[1]) - (32767 / 32768)) < 1e-5


def test_strip_bold_asterisks():
    assert strip_markdown("**Estudiar Álgebra**") == "Estudiar Álgebra"
    assert strip_markdown("Got it — **run** at 19:00") == (
        "Got it — run at 19:00"
    )


def test_strip_italics_and_stray_markers():
    assert strip_markdown("*hola*") == "hola"
    assert strip_markdown("**solo abierta") == "solo abierta"
    assert strip_markdown("__bold__ and _italic_") == "bold and italic"


def test_sanitize_for_tts_drops_markdown_and_emoji():
    out = sanitize_for_tts("I'm fine! 😊 **Estudiar Álgebra**")
    assert "**" not in out
    assert "😊" not in out
    assert "Estudiar Álgebra" in out
    assert "I'm fine!" in out


def test_tasks_create_strips_markdown_from_title(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
    )
    result = task_tools.tasks_create(title="**Estudiar Álgebra**")
    assert result["ok"] is True
    assert result["proposed"] is True
    confirmed = task_tools.tasks_confirm_pending()
    assert confirmed["task"]["title"] == "Estudiar Álgebra"
    assert plain_title(confirmed["task"]["title"]) == "Estudiar Álgebra"
