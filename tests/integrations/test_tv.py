"""Unit tests for Google TV helpers (no live TV required)."""

from __future__ import annotations

import pytest

from tools.tv import (
    APP_ALIASES,
    build_stremio_deep_link,
    build_stremio_search_link,
    is_configured,
    resolve_app,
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


def test_build_stremio_search_link_encodes_full_query():
    assert build_stremio_search_link("Resident Evil 2026") == (
        "stremio:///search?search=Resident%20Evil%202026"
    )


def test_stremio_play_opens_search_with_full_query(monkeypatch):
    import tools.tv as tv_mod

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
    result = tv_mod.stremio_play("Resident Evil 2026", media_type="movie")
    assert result["ok"] is True
    assert result["mode"] == "search"
    # media_type folds into the search string — /search has no type filter.
    assert result["search_query"] == "Resident Evil 2026 movie"
    assert result["target"] == (
        "stremio:///search?search=Resident%20Evil%202026%20movie"
    )


def test_stremio_play_does_not_duplicate_type_hint(monkeypatch):
    import tools.tv as tv_mod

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
    result = tv_mod.stremio_play("Resident Evil movie 2026", media_type="movie")
    assert result["search_query"] == "Resident Evil movie 2026"


def test_stremio_play_appends_season_episode_to_search(monkeypatch):
    import tools.tv as tv_mod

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
    result = tv_mod.stremio_play(
        "The Office", media_type="series", season=2, episode=3
    )
    assert result["mode"] == "search"
    assert result["search_query"] == "The Office series S02E03"
    assert "The%20Office%20series%20S02E03" in result["target"]


def test_stremio_play_imdb_id_opens_detail(monkeypatch):
    import tools.tv as tv_mod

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
    result = tv_mod.stremio_play("tt0903747", media_type="series")
    assert result["ok"] is True
    assert result["mode"] == "detail"
    assert result["matched_id"] == "tt0903747"
    assert result["target"].startswith("stremio:///detail/series/")
