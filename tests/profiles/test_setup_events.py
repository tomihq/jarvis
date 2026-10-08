"""NDJSON event protocol for Go-owned setup UI."""

from __future__ import annotations

import json

from jarvis_cli.setup import events


def test_emit_ndjson(capsys):
    events.enable_events(True)
    events.phase_started("core_deps", "Core dependencies")
    events.progress("core_deps", 0.25, "Downloading torch…", eta_seconds=90)
    events.done(True, "ok")
    events.enable_events(False)

    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 3
    first = json.loads(out[0])
    assert first["event"] == "phase_started"
    assert first["id"] == "core_deps"
    mid = json.loads(out[1])
    assert mid["value"] == 0.25
    assert mid["eta_seconds"] == 90
    assert mid["message"] == "Downloading torch…"
    last = json.loads(out[2])
    assert last["ok"] is True


def test_human_suppressed_in_events_mode(capsys):
    events.enable_events(True)
    events.human("should not appear")
    events.enable_events(False)
    assert capsys.readouterr().out == ""
