from agents.agent import Agent, _spotify_play_confirmation


def test_claims_spotify_playing():
    assert Agent._claims_spotify_action('Playing "Shoot to Thrill" by AC/DC.')
    assert Agent._claims_spotify_action("Paused.")
    assert not Agent._claims_spotify_action("What can I help with?")
    assert not Agent._claims_spotify_action("It's raining in Buenos Aires.")


def test_play_confirmation_from_tool():
    assert (
        _spotify_play_confirmation(
            {
                "matched_title": "Paul Rodriguez",
                "matched_artists": "Logic",
            }
        )
        == 'Playing "Paul Rodriguez" by Logic.'
    )
    assert "Couldn't play" in _spotify_play_confirmation(
        {"error": "No device"}
    )
