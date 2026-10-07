"""Exclusive voice/text input channel."""

from features.session.input_channel import InputChannel


def test_cycle_mode_voice_text_both():
    ch = InputChannel(mode="voice")
    assert ch.cycle_mode() == "text"
    assert ch.cycle_mode() == "both"
    assert ch.cycle_mode() == "voice"


def test_text_rejected_in_voice_mode():
    ch = InputChannel(mode="voice")
    assert ch.submit_text("hello") == {
        "ok": False,
        "error": "text_disabled",
    }


def test_mutex_blocks_overlapping_turns():
    ch = InputChannel(mode="both")
    assert ch.try_begin_turn("voice") is True
    assert ch.try_begin_turn("text") is False
    assert ch.submit_text("hi")["ok"] is False
    assert ch.submit_text("hi")["error"] == "busy"
    ch.end_turn()
    assert ch.submit_text("hi") == {"ok": True}
    assert ch.pop_text() == "hi"


def test_idle_listening_must_not_look_busy():
    """Regression: mic listen used to hold the lock → typed reply = busy."""
    ch = InputChannel(mode="both")
    # No turn acquired → simulating idle listen / post-reply.
    assert ch.busy is False
    assert ch.submit_text("follow up") == {"ok": True}


def test_queued_text_blocks_second_submit():
    ch = InputChannel(mode="text")
    assert ch.submit_text("one")["ok"] is True
    assert ch.submit_text("two") == {"ok": False, "error": "busy"}


def test_voice_turn_forbidden_in_text_mode():
    ch = InputChannel(mode="text")
    assert ch.try_begin_turn("voice") is False
    assert ch.try_begin_turn("text") is True
    ch.end_turn()


def test_session_request_from_text():
    ch = InputChannel(mode="both")
    assert ch.consume_session_request() is False
    ch.submit_text("hey")
    assert ch.consume_session_request() is True
    assert ch.consume_session_request() is False


def test_bus_activity_emits():
    from features.ui.events import EventBus

    bus = EventBus()
    events: list[dict] = []
    bus.subscribe(events.append)
    bus.activity("Thinking…", source="text")
    assert events[-1]["type"] == "activity"
    assert events[-1]["message"] == "Thinking…"
