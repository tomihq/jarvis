from tools.spotify import _meaningful_diff, _normalize_playback


def test_normalize_empty():
    assert _normalize_playback(None)["active"] is False
    assert _normalize_playback({})["active"] is False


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
