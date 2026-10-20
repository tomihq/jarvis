"""Barge-in: the turn gate, tool results, and what audio actually played."""

import subprocess

from agents.runtime import TurnContext
from agents.tool_cancel import (
    CancelToken,
    EffectLedger,
    ToolPolicy,
    cancelled_result,
    effect_key,
    gate_before_launch,
    not_started_result,
    settle_tool_result,
    terminate_process_group,
    unknown_result,
)
from features.audio.barge import DuckTracker, Preroll, push_interrupt, set_mode
from features.audio.spoken_prefix import (
    AudioSpan,
    audible_frame_count,
    spoken_text,
)
from state.barge_config import (
    DUCK_AFTER_MS,
    PLAYBACK_SAFETY_MS,
    PREROLL_TRIM_NO_AEC_MS,
    TOOL_ABANDON_TIMEOUT,
    VAD_SUSTAINED_MS,
)
from state.jarvis_state import JarvisState
from state.turn_gate import TurnGate


def test_stop_in_idle_or_cancelling_is_a_noop():
    gate = TurnGate()
    assert gate.request_stop() is False
    assert gate.phase == "idle"
    turn_id = gate.start()
    assert gate.request_stop() is True
    assert gate.phase == "cancelling"
    assert gate.request_stop() is False
    assert gate.phase == "cancelling"
    gate.finish(turn_id)
    assert gate.phase == "idle"


def test_stale_turn_id_is_ignored():
    gate = TurnGate()
    first = gate.start()
    gate.finish(first)
    second = gate.start()
    assert gate.request_stop(first) is False
    assert gate.phase == "thinking"
    assert gate.matches(first) is False
    assert gate.request_stop(second) is True
    gate.finish(second)


def test_enter_during_cancelling_sends_once_on_idle():
    gate = TurnGate()
    turn_id = gate.start()
    assert gate.queue_send("next question") is False
    gate.request_stop()
    assert gate.queue_send("next question") is True
    assert gate.queue_send("ignored second") is True
    assert gate.pop_queued() is None
    gate.finish(turn_id)
    assert gate.pop_queued() == "next question"
    assert gate.pop_queued() is None


def test_interrupt_keeps_spoken_prefix_and_one_shot_note(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )
    state.session.remember_user("explain this")
    state.session.remember_assistant(
        "The full answer that was not all spoken."
    )
    kept = state.session.interrupt_last_assistant("The full answer")
    assert kept == "The full answer"
    assert state.session.history()[-1]["content"] == "The full answer"
    state.session.remember_user("go on")
    turn = TurnContext(state=state, cfg={}, actor="general")
    messages = turn.build_messages()
    roles = [m["role"] for m in messages]
    assert roles[-3:] == ["assistant", "system", "user"]
    assert "interrupted after these words: The full answer" in messages[-2]["content"]
    again = TurnContext(state=state, cfg={}, actor="general")
    follow = again.build_messages()
    assert all(
        "interrupted after" not in (m.get("content") or "")
        for m in follow
        if m["role"] == "system" or m == follow[-1]
    )
    assert not any(
        "interrupted after" in (m.get("content") or "") for m in follow[1:]
    )


def test_cut_before_speech_leaves_no_assistant_text(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        delayed_jobs_path=tmp_path / "jobs.json",
        pending_confirm_path=tmp_path / "pending.json",
        bind_session_history=False,
    )
    state.session.remember_user("hi")
    state.session.remember_assistant("secret tail")
    state.session.interrupt_last_assistant("")
    assert all(m["role"] != "assistant" for m in state.session.history())
    assert state.session.has_interrupt_line()


def test_pending_tool_does_not_start():
    token = CancelToken()
    token.cancel()
    held = gate_before_launch(token, "web_search")
    assert held == not_started_result("web_search")
    assert held["status"] == "not_started"


def test_every_started_call_can_carry_a_result():
    token = CancelToken()
    assert gate_before_launch(token, "web_search") is None
    token.cancel()
    settled = settle_tool_result(
        ToolPolicy("none", "hard"),
        "web_search",
        {"ok": True, "hits": [1]},
        token,
        elapsed=0.01,
    )
    assert settled["status"] == "cancelled"
    assert "hits" not in settled


def test_cooperative_timeout_is_unknown_not_cancelled():
    token = CancelToken()
    token.cancel()
    settled = settle_tool_result(
        ToolPolicy("none", "cooperative"),
        "ask_specialist",
        {"ok": True, "summary": "still working"},
        token,
        elapsed=TOOL_ABANDON_TIMEOUT,
    )
    assert settled["status"] == "unknown"
    assert settled["reason"] == "abandoned"
    assert settled != cancelled_result("ask_specialist")


def test_idempotency_key_does_not_repeat_the_effect():
    ledger = EffectLedger()
    key = effect_key("tasks_add", {"title": "milk"})
    calls = {"n": 0}

    def run():
        prior = ledger.already(key)
        if prior is not None:
            return prior
        calls["n"] += 1
        result = {"ok": True, "title": "milk"}
        ledger.remember(key, result)
        return result

    assert run()["ok"] is True
    assert run()["title"] == "milk"
    assert calls["n"] == 1


def test_subprocess_dies_without_orphan():
    proc = subprocess.Popen(
        [
            "python3",
            "-c",
            "import signal, time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "time.sleep(30)",
        ],
        start_new_session=True,
    )
    how = terminate_process_group(proc.pid, grace=0.3)
    proc.wait(timeout=2)
    assert how == "killed"
    assert proc.poll() is not None


def test_cut_on_sentence_boundary_keeps_that_sentence_only():
    spans = [
        AudioSpan(0, 1000, "First sentence."),
        AudioSpan(1000, 2000, "Second sentence."),
    ]
    assert spoken_text(spans, 1000) == "First sentence."
    assert "Second" not in spoken_text(spans, 1000)


def test_mid_sentence_cut_stops_on_a_word():
    spans = [AudioSpan(0, 100, "alpha bravo charlie")]
    heard = spoken_text(spans, 50)
    assert heard == "alpha"
    assert "charlie" not in heard
    assert len(heard) <= len("alpha bravo charlie")


def test_cut_before_first_chunk_is_empty():
    spans = [AudioSpan(0, 1000, "Hello there.")]
    safety = 50
    audible = audible_frame_count(
        40,
        latency_frames=0,
        safety_frames=safety,
    )
    assert audible == 0
    assert spoken_text(spans, audible) == ""
    assert PLAYBACK_SAFETY_MS == 50


def test_speaker_bleed_does_not_cut_but_a_voice_on_top_does():
    from features.audio.barge import BargeEar

    ear = BargeEar()
    for _ in range(40):
        assert ear.feed(0.02, vad=True, dt_ms=30) != "cut"
    jumped = "none"
    for _ in range(12):
        jumped = ear.feed(0.08, vad=True, dt_ms=30)
    assert jumped == "cut"


def test_mic_stays_open_while_speaking_without_echo_cancel(monkeypatch):
    import features.audio.barge as barge

    monkeypatch.setattr(barge, "echo_cancel_available", lambda: False)
    barge._mode = None
    assert barge.current_mode() == "auto"
    assert barge.loud_enough(0.01, aec=False) is False
    assert barge.loud_enough(0.05, aec=False) is True


def test_push_to_interrupt_never_cuts_from_the_mic():
    set_mode("push-to-interrupt")
    tracker = DuckTracker()
    for _ in range(20):
        assert tracker.feed(
            speech=True,
            dt_ms=VAD_SUSTAINED_MS,
            mode="push-to-interrupt",
        ) == "none"
    from state.turn_gate import turn_gate

    if turn_gate.phase != "idle":
        turn_gate.finish(turn_gate.turn_id)
    assert push_interrupt() is False
    assert turn_gate.phase == "idle"


def test_false_alarm_restores_volume_without_a_cut():
    set_mode("auto")
    tracker = DuckTracker()
    assert tracker.feed(speech=True, dt_ms=DUCK_AFTER_MS, mode="auto") == "duck"
    assert tracker.feed(speech=False, dt_ms=300, mode="auto") == "restore"


def test_sustained_speech_cuts_only_in_auto():
    tracker = DuckTracker()
    assert tracker.feed(speech=True, dt_ms=VAD_SUSTAINED_MS, mode="auto") == "cut"


def test_preroll_keeps_the_start_and_trims_without_aec():
    rate = 1000
    roll = Preroll(rate, ms=800)
    roll.push(list(range(800)))
    with_aec = roll.snapshot(aec=True)
    assert with_aec[0] == 0
    trimmed = roll.snapshot(aec=False)
    assert trimmed[0] == PREROLL_TRIM_NO_AEC_MS
    assert trimmed[-1] == 799


def test_unknown_result_is_not_labelled_cancelled():
    body = unknown_result("computer_click")
    assert body["status"] == "unknown"
    assert body["status"] != "cancelled"
