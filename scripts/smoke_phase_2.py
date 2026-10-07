#!/usr/bin/env python3
"""Non-interactive smoke for phase 2 (personal trust).

USER/MEMORY scopes + session_search FTS under a tmp profile — no voice.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-smoke2-"))
    os.environ["JARVIS_DATA_ROOT"] = str(tmp / "data")
    os.environ["JARVIS_CONFIG_ROOT"] = str(tmp / "config")
    os.environ["JARVIS_PROFILE"] = "smoke2"

    import config

    config.apply_profile("smoke2")
    config.ensure_dirs()

    from state.jarvis_state import JarvisState
    from tools import memory_tools, session_search_tools

    state = JarvisState.create()

    # Dual scope: preference → user
    memory_tools.set_turn_user_text("I prefer short answers")
    r = memory_tools.memory_remember(
        "I prefer short answers",
        kind="preference",
        always_inject=True,
        scope="user",
    )
    assert r["ok"] is True
    assert r["entry"]["scope"] == "user"
    print("USER remember OK")

    memory_tools.set_turn_user_text(
        "Remember that Project jarvis uses local Ollama"
    )
    r2 = memory_tools.memory_remember(
        "Project jarvis uses local Ollama",
        kind="project",
        scope="memory",
    )
    assert r2["ok"] is True
    assert r2["entry"]["scope"] == "memory"
    memory_tools.clear_turn_user_text()

    listed_user = memory_tools.memory_list(scope="user")
    assert listed_user["count"] == 1
    assert "short answers" in listed_user["entries"][0]["content"]

    ctx = state.long_term.always_inject_context()
    assert "short answers" in ctx
    assert "[user/" in ctx
    print("always_inject prefers USER OK")

    # Session history + search
    state.session.remember_user(
        "Remember that I prefer short answers please"
    )
    state.session.remember_assistant(
        "Got it — I'll keep replies short."
    )
    # Live window trim must not erase durable history
    for i in range(10):
        state.session.remember_user(f"filler turn {i}")
    assert len(state.session.history()) <= 6

    found = session_search_tools.session_search("short answers")
    assert found["ok"] is True
    assert found["count"] >= 1
    blob = " ".join(h["content"] for h in found["hits"])
    assert "short answers" in blob.lower()
    print(f"session_search OK hits={found['count']}")

    # Profile isolation: other profile does not see this history
    config.apply_profile("other")
    config.ensure_dirs()
    other = JarvisState.create()
    other_hits = session_search_tools.session_search("short answers")
    # rebound to other's empty store
    assert other_hits["count"] == 0
    other_mem = memory_tools.memory_list(scope="user")
    assert other_mem["count"] == 0
    print("profile isolation OK")

    print(f"✓ smoke-phase-2 OK ({tmp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
