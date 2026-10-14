"""Unit tests for Google TV helpers (no live TV required)."""

from __future__ import annotations

import pytest

from tools.tv import (
    APP_ALIASES,
    build_stremio_deep_link,
    is_configured,
    resolve_app,
    _title_score,
)


def test_resolve_stremio_alias():
    assert resolve_app("stremio") == "stremio://"
    assert resolve_app("Stremio") == "stremio://"
    assert resolve_app("streamio") == "stremio://"


def test_resolve_deep_link_aliases():
    assert resolve_app("youtube") == "https://www.youtube.com"
    assert resolve_app("netflix") == "netflix://"


def test_resolve_raw_package():
    assert resolve_app("com.example.foo") == "com.example.foo"


def test_resolve_url_passthrough():
    assert resolve_app("https://www.disneyplus.com") == (
        "https://www.disneyplus.com"
    )


def test_resolve_unknown_raises():
    with pytest.raises(ValueError, match="Unknown TV app"):
        resolve_app("not-a-real-app")


def test_resolve_empty_raises():
    with pytest.raises(ValueError, match="empty"):
        resolve_app("  ")


def test_aliases_include_stremio():
    assert "stremio" in APP_ALIASES


def test_is_configured_false_without_files(tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "TV_CONFIG", tmp_path / "tv.json")
    monkeypatch.setattr(config, "TV_CERT", tmp_path / "cert.pem")
    monkeypatch.setattr(config, "TV_KEY", tmp_path / "key.pem")
    assert is_configured() is False


def test_is_configured_true_with_files(tmp_path, monkeypatch):
    import json
    import config

    cfg = tmp_path / "tv.json"
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cfg.write_text(json.dumps({"host": "192.168.1.50"}), encoding="utf-8")
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    monkeypatch.setattr(config, "TV_CONFIG", cfg)
    monkeypatch.setattr(config, "TV_CERT", cert)
    monkeypatch.setattr(config, "TV_KEY", key)
    assert is_configured() is True


def test_launch_app_uses_resolved_target(tmp_path, monkeypatch):
    import json
    import config
    import tools.tv as tv_mod

    cfg = tmp_path / "tv.json"
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cfg.write_text(json.dumps({"host": "192.168.1.50"}), encoding="utf-8")
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    monkeypatch.setattr(config, "TV_CONFIG", cfg)
    monkeypatch.setattr(config, "TV_CERT", cert)
    monkeypatch.setattr(config, "TV_KEY", key)

    captured: dict = {}

    class FakeRemote:
        host = "192.168.1.50"

        def send_launch_app_command(self, target: str) -> None:
            captured["target"] = target

        def disconnect(self) -> None:
            pass

    async def fake_with_remote(action):
        return action(FakeRemote())

    monkeypatch.setattr(tv_mod, "_with_remote", fake_with_remote)
    monkeypatch.setattr(
        tv_mod, "_run", lambda coro: __import__("asyncio").run(coro)
    )

    result = tv_mod.launch_app("stremio")
    assert result["ok"] is True
    assert result["target"] == "stremio://"
    assert captured["target"] == "stremio://"


def test_build_stremio_movie_link():
    assert build_stremio_deep_link("tt1375666", "movie") == (
        "stremio:///detail/movie/tt1375666/tt1375666?autoPlay=true"
    )


def test_build_stremio_series_episode_link():
    link = build_stremio_deep_link(
        "tt0903747", "series", season=2, episode=3
    )
    assert link == (
        "stremio:///detail/series/tt0903747/tt0903747:2:3?autoPlay=true"
    )


def test_title_score_prefers_exact():
    assert _title_score("Breaking Bad", "Breaking Bad") == 1.0
    assert _title_score("Breaking Bad", "Breaking Bad: The Movie") >= 0.7
    assert _title_score("Breaking Bad", "Unrelated Show") < 0.35


def test_stremio_play_uses_catalog_and_launches(monkeypatch):
    import tools.tv as tv_mod

    monkeypatch.setattr(
        tv_mod,
        "search_stremio_catalog",
        lambda query, media_type=None: [
            {
                "id": "tt0903747",
                "type": "series",
                "name": "Breaking Bad",
                "releaseInfo": "2008-2013",
            }
        ],
    )
    monkeypatch.setattr(
        tv_mod,
        "launch_app",
        lambda target: {
            "ok": True,
            "action": "launch",
            "app": target,
            "target": target,
        },
    )
    result = tv_mod.stremio_play("Breaking Bad", media_type="series")
    assert result["ok"] is True
    assert result["matched_id"] == "tt0903747"
    assert "tt0903747" in result["target"]
    assert result["target"].startswith("stremio:///detail/series/")


def test_stremio_play_catalog_timeout_returns_friendly_error(monkeypatch):
    import tools.tv as tv_mod

    def boom(query, media_type=None):
        raise RuntimeError(
            "title lookup timed out — Stremio's catalog was slow. "
            "Try again in a moment."
        )

    monkeypatch.setattr(tv_mod, "search_stremio_catalog", boom)
    result = tv_mod.stremio_play("Inception", media_type="movie")
    assert result["ok"] is False
    assert "timed out" in result["error"]
    assert "Try again" in result["error"]


def test_fetch_cinemeta_retries_transient_timeout(monkeypatch):
    import time as time_mod
    import urllib.error
    import urllib.request

    import tools.tv as tv_mod

    calls = {"n": 0}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return (
                b'{"metas":[{"imdb_id":"tt1375666","type":"movie",'
                b'"name":"Inception","releaseInfo":"2010"}]}'
            )

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise urllib.error.URLError(TimeoutError("timed out"))
        return _Resp()

    monkeypatch.setattr(time_mod, "sleep", lambda *_: None)
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    metas = tv_mod._fetch_cinemeta("movie", "Inception")
    assert calls["n"] == 3
    assert metas[0]["id"] == "tt1375666"


def test_catalog_failure_message_softens_timeout():
    import tools.tv as tv_mod

    msg = tv_mod._catalog_failure_message(
        ["movie: The read operation timed out"]
    )
    assert "timed out" in msg.lower()
    assert "Try again" in msg
    assert "read operation" not in msg
