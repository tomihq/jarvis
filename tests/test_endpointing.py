from features.audio.endpointing import seems_complete


def test_complete_short_commands():
    assert seems_complete("open firefox")
    assert seems_complete("mute")
    assert seems_complete("volume up")
    assert seems_complete("What's the weather in Buenos Aires?")


def test_incomplete_thinking():
    assert not seems_complete("")
    assert not seems_complete("open")
    assert not seems_complete("I want you to")
    assert not seems_complete("can you")
    assert not seems_complete("turn the")
    assert not seems_complete("what's the")
    assert not seems_complete("I was thinking about...")
    assert not seems_complete("I was thinking about")
    assert not seems_complete("Yeah so I was um")


def test_chat_waits_for_hard_gap():
    # Conversational speech should NOT soft-close early.
    assert not seems_complete("I was thinking about dinner plans")
    assert not seems_complete("Tell me a story about space")
