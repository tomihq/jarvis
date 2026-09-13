"""Unit tests for Google TV helpers (no live TV required)."""

from __future__ import annotations

import pytest

from tools.tv import APP_ALIASES, is_configured, resolve_app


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
    import tools.tv as tv_mod

    monkeypatch.setattr(tv_mod, "TV_CONFIG", tmp_path / "tv.json")
    monkeypatch.setattr(tv_mod, "TV_CERT", tmp_path / "cert.pem")
    monkeypatch.setattr(tv_mod, "TV_KEY", tmp_path / "key.pem")
    assert is_configured() is False


def test_is_configured_true_with_files(tmp_path, monkeypatch):
    import json
    import tools.tv as tv_mod

    cfg = tmp_path / "tv.json"
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cfg.write_text(json.dumps({"host": "192.168.1.50"}), encoding="utf-8")
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    monkeypatch.setattr(tv_mod, "TV_CONFIG", cfg)
    monkeypatch.setattr(tv_mod, "TV_CERT", cert)
    monkeypatch.setattr(tv_mod, "TV_KEY", key)
    assert is_configured() is True


def test_launch_app_uses_resolved_target(tmp_path, monkeypatch):
    import json
    import tools.tv as tv_mod

    cfg = tmp_path / "tv.json"
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cfg.write_text(json.dumps({"host": "192.168.1.50"}), encoding="utf-8")
    cert.write_text("cert", encoding="utf-8")
    key.write_text("key", encoding="utf-8")
    monkeypatch.setattr(tv_mod, "TV_CONFIG", cfg)
    monkeypatch.setattr(tv_mod, "TV_CERT", cert)
    monkeypatch.setattr(tv_mod, "TV_KEY", key)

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
    monkeypatch.setattr(tv_mod, "_run", lambda coro: __import__("asyncio").run(coro))

    result = tv_mod.launch_app("stremio")
    assert result["ok"] is True
    assert result["target"] == "stremio://"
    assert captured["target"] == "stremio://"
