"""Regression: path → domain map must not pull unrelated suites."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO / "scripts" / "test_domains.py"


def _load():
    spec = importlib.util.spec_from_file_location("test_domains", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_memory_change_does_not_select_computer():
    td = _load()
    domains = td.resolve_domains(
        ["state/long_term_memory.py", "tools/memory_tools.py"]
    )
    assert domains == ["memory"]
    assert "computer" not in domains


def test_manual_scripts_are_ignored():
    td = _load()
    assert td.resolve_domains(["scripts/manual/vision_locate.py"]) == []


def test_agent_entrypoint_is_core_not_computer_or_stress():
    td = _load()
    domains = td.resolve_domains(["agents/agent.py"])
    assert "agents" in domains
    assert "computer" not in domains
    assert "stress" not in domains


def test_tests_domain_folder_maps_to_itself():
    td = _load()
    assert td.resolve_domains(["tests/computer/test_screen_safety.py"]) == [
        "computer"
    ]
