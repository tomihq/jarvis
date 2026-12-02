"""GET /api/ready stays 503 until UiServer.mark_ready()."""

from __future__ import annotations

import importlib.util
import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from features.ui.server import UiServer

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_wait_core():
    path = REPO_ROOT / "scripts" / "wait_core.py"
    spec = importlib.util.spec_from_file_location("jarvis_wait_core", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _get(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=2.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        return exc.code, body


@pytest.fixture
def ui_server():
    port = _free_port()
    server = UiServer(host="127.0.0.1", port=port)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_api_ready_503_until_mark_ready(ui_server: UiServer):
    url = f"{ui_server.url}/api/ready"
    status, body = _get(url)
    assert status == 503
    assert body == {"ready": False}
    assert ui_server.core_ready is False

    ui_server.mark_ready()

    status, body = _get(url)
    assert status == 200
    assert body == {"ready": True}
    assert ui_server.core_ready is True


def test_wait_until_ready_succeeds_after_mark(ui_server: UiServer):
    wait_core = _load_wait_core()
    url = f"{ui_server.url}/api/ready"
    assert wait_core.wait_until_ready(url, timeout=0.5) is False

    ui_server.mark_ready()
    assert wait_core.wait_until_ready(url, timeout=2.0) is True


def test_ready_exposes_startup_stage_and_rejects_wrong_profile(ui_server: UiServer):
    wait_core = _load_wait_core()
    url = f"{ui_server.url}/api/ready"
    ui_server.profile_id = "setup-test"
    ui_server.mark_starting("Loading speech recognition")
    assert _get(url) == (503, {
        "ready": False, "profile": "setup-test", "stage": "Loading speech recognition",
    })
    ui_server.mark_ready()
    assert wait_core.wait_until_ready(url, timeout=2.0, profile="another-profile") is False
    assert wait_core.wait_until_ready(url, timeout=2.0, profile="setup-test") is True
