"""Auto-mark tests from their domain directory (tests/<domain>/...)."""

from __future__ import annotations

from pathlib import Path

import pytest

DOMAINS = (
    "memory",
    "health",
    "tasks",
    "computer",
    "agents",
    "session",
    "integrations",
    "system",
    "audio",
    "profiles",
    "stress",
)


def pytest_collection_modifyitems(config, items):
    tests_root = Path(__file__).resolve().parent
    for item in items:
        try:
            rel = Path(item.path).resolve().relative_to(tests_root)
        except ValueError:
            continue
        if not rel.parts:
            continue
        domain = rel.parts[0]
        if domain in DOMAINS:
            item.add_marker(getattr(pytest.mark, domain))
