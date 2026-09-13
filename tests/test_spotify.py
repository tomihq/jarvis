from tools.spotify import (
    _is_restriction_error,
    _meaningful_diff,
    _normalize_playback,
    _pick_preferred_device,
    _playback_target_for_track,
)


def test_playback_target_prefers_album_context():
    track = {
        "uri": "spotify:track:abc",
        "album": {"uri": "spotify:album:xyz"},
    }
    assert _playback_target_for_track(track) == {
        "context_uri": "spotify:album:xyz",
        "offset": {"uri": "spotify:track:abc"},
    }


def test_playback_target_falls_back_to_uris():
    track = {"uri": "spotify:track:abc", "album": {}}
    assert _playback_target_for_track(track) == {"uris": ["spotify:track:abc"]}


def test_is_restriction_error():
    assert _is_restriction_error(
        Exception(
            "HTTP Error for POST to https://api.spotify.com/v1/me/player/previous "
            "returned 403 due to Player command failed: Restriction violated"
        )
    )
    assert not _is_restriction_error(Exception("no active device found"))


def test_normalize_empty():
    assert _normalize_playback(None)["active"] is False
    assert _normalize_playback({})["active"] is False


def test_pick_prefers_computer_over_phone():
    phone = {
        "id": "phone-1",
        "type": "Smartphone",
        "is_active": True,
        "name": "Pixel",
    }
    pc = {
        "id": "pc-1",
        "type": "Computer",
        "is_active": False,
        "name": "tomihq-pc",
    }
    picked = _pick_preferred_device([phone, pc])
    assert picked is not None
    assert picked["id"] == "pc-1"


def test_pick_active_computer_first():
    idle_pc = {"id": "pc-idle", "type": "Computer", "is_active": False}
    active_pc = {"id": "pc-active", "type": "Computer", "is_active": True}
    picked = _pick_preferred_device([idle_pc, active_pc])
    assert picked is not None
    assert picked["id"] == "pc-active"


def test_pick_falls_back_to_phone():
    phone = {"id": "phone-1", "type": "Smartphone", "is_active": False}
    picked = _pick_preferred_device([phone])
    assert picked is not None
    assert picked["id"] == "phone-1"


def test_rank_tracks_picks_semantic_best():
    from tools import spotify as spotify_mod

    tracks = [
        {
            "name": "Kon Queso",
            "artists": [{"name": "MF DOOM"}],
            "uri": "spotify:track:bad",
        },
        {
            "name": "Shoot to Thrill",
            "artists": [{"name": "AC/DC"}],
            "uri": "spotify:track:good",
        },
        {
            "name": "Moneytalks",
            "artists": [{"name": "AC/DC"}],
            "uri": "spotify:track:other",
        },
    ]
    ranked = spotify_mod._rank_tracks_by_query("Shoot the Trail ACDC", tracks)
    assert ranked is not None
    track, score = ranked
    assert track["name"] == "Shoot to Thrill"
    assert score > 0.5


def test_track_label():
    from tools.spotify import _track_label

    assert (
        _track_label(
            {"name": "Instant Crush", "artists": [{"name": "Daft Punk"}]}
        )
        == "Instant Crush by Daft Punk"
    )


def test_normalize_track():
    raw = {
        "is_playing": True,
        "progress_ms": 12000,
        "item": {
            "id": "abc",
            "name": "Instant Crush",
            "duration_ms": 337000,
            "artists": [{"name": "Daft Punk"}, {"name": "Julian Casablancas"}],
            "album": {
                "name": "Random Access Memories",
                "images": [{"url": "https://example.com/art.jpg"}],
            },
        },
    }
    snap = _normalize_playback(raw)
    assert snap["active"] is True
    assert snap["track_id"] == "abc"
    assert snap["title"] == "Instant Crush"
    assert snap["artists"] == "Daft Punk, Julian Casablancas"
    assert snap["progress_ms"] == 12000
    assert snap["duration_ms"] == 337000
    assert snap["is_playing"] is True
    assert snap["album_art_url"] == "https://example.com/art.jpg"


def test_meaningful_diff_track_change():
    prev = {
        "active": True,
        "track_id": "a",
        "is_playing": True,
        "progress_ms": 1000,
        "_published_at": 0,
    }
    cur = {
        "active": True,
        "track_id": "b",
        "is_playing": True,
        "progress_ms": 0,
    }
    assert _meaningful_diff(prev, cur) is True


def test_meaningful_diff_pause():
    prev = {
        "active": True,
        "track_id": "a",
        "is_playing": True,
        "progress_ms": 1000,
        "_published_at": 0,
    }
    cur = {
        "active": True,
        "track_id": "a",
        "is_playing": False,
        "progress_ms": 1000,
    }
    assert _meaningful_diff(prev, cur) is True
