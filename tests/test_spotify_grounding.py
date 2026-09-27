from agents.tool_grounding import (
    SPOTIFY_RULE,
    ToolGrounding,
    default_grounding,
    spotify_play_confirmation,
)


def test_claims_spotify_playing():
    assert SPOTIFY_RULE.claims('Playing "Shoot to Thrill" by AC/DC.')
    assert SPOTIFY_RULE.claims("Paused.")
    assert not SPOTIFY_RULE.claims("What can I help with?")
    assert not SPOTIFY_RULE.claims("It's raining in Buenos Aires.")
    assert not SPOTIFY_RULE.claims(
        "This project lets you perform tasks like playing music."
    )


def test_claims_invented_spotify_search_failure():
    assert SPOTIFY_RULE.claims(
        'I couldn\'t find a way to play "War Machine" on Spotify '
        "or any music service."
    )
    assert SPOTIFY_RULE.claims(
        'I couldn\'t find a specific track or artist named "War Machine" '
        "on Spotify."
    )
    assert SPOTIFY_RULE.claims(
        'I couldn\'t find "Word Machine" by ACDSee on Spotify.'
    )
    assert SPOTIFY_RULE.claims(
        'I don\'t have any music named "ACDSee" in Spotify.'
    )
    assert SPOTIFY_RULE.claims(
        "I don't have direct access to Spotify or music playback features."
    )
    assert SPOTIFY_RULE.claims(
        "I can open Spotify for you, but I don't have any music to play "
        "under that name."
    )


def test_ungrounded_search_failure_retries():
    grounding = default_grounding(set(SPOTIFY_RULE.tools))
    first = grounding.review(
        'I couldn\'t find "War Machine" on Spotify.',
        tools_used=set(),
    )
    assert first.retry
    assert "spotify_play" in (first.nudge or "")


def test_ungrounded_capability_refusal_retries():
    grounding = default_grounding(set(SPOTIFY_RULE.tools))
    first = grounding.review(
        "I don't have direct access to Spotify or music playback features. "
        "I can't play music on Spotify or any platform right now.",
        tools_used=set(),
    )
    assert first.retry
    assert "spotify_play" in (first.nudge or "")
    assert "lack Spotify" in (first.nudge or "")


def test_play_confirmation_from_tool():
    assert (
        spotify_play_confirmation(
            {
                "matched_title": "Paul Rodriguez",
                "matched_artists": "Logic",
            }
        )
        == 'Playing "Paul Rodriguez" by Logic.'
    )
    assert "Couldn't play" in spotify_play_confirmation(
        {"error": "No device"}
    )


def test_ungrounded_claim_retries_then_falls_back():
    grounding = default_grounding(set(SPOTIFY_RULE.tools))

    first = grounding.review('Playing "Foo".', tools_used=set())
    assert first.retry
    assert first.nudge

    second = grounding.review('Playing "Foo".', tools_used=set())
    assert not second.retry
    assert "didn't actually change Spotify" in second.answer


def test_play_result_rewrites_final_answer():
    grounding = ToolGrounding([SPOTIFY_RULE], set(SPOTIFY_RULE.tools))
    grounding.observe(
        "spotify_play",
        {"matched_title": "Instant Crush", "matched_artists": "Daft Punk"},
    )
    verdict = grounding.review("Sure, on it.", tools_used={"spotify_play"})
    assert verdict.answer == 'Playing "Instant Crush" by Daft Punk.'


def test_disabled_when_spotify_tools_unavailable():
    grounding = default_grounding(set())
    verdict = grounding.review('Playing "Foo".', tools_used=set())
    assert not verdict.retry
    assert verdict.answer == 'Playing "Foo".'


def test_prose_tool_call_retries_then_falls_back():
    grounding = default_grounding(set(SPOTIFY_RULE.tools))

    first = grounding.review(
        '.spotify_play("Shoot to Thrill")',
        tools_used=set(),
    )
    assert first.retry
    assert first.nudge
    assert "spotify_play" in (first.log or "")

    second = grounding.review(
        'spotify_play("Shoot to Thrill by ACDC")',
        tools_used=set(),
    )
    assert not second.retry
    assert "didn't actually change Spotify" in second.answer


def test_claim_retry_then_prose_falls_back():
    """After an ungrounded claim retry, prose tool syntax must not be spoken."""
    grounding = default_grounding(set(SPOTIFY_RULE.tools))

    first = grounding.review('Playing "Foo".', tools_used=set())
    assert first.retry

    second = grounding.review(
        '.spotify_play("Shoot to Thrill")',
        tools_used=set(),
    )
    assert not second.retry
    assert "didn't actually change Spotify" in second.answer


def test_prose_pause_is_detected():
    grounding = default_grounding(set(SPOTIFY_RULE.tools))
    verdict = grounding.review("spotify_pause()", tools_used=set())
    assert verdict.retry
    assert "spotify_pause" in (verdict.log or "")
