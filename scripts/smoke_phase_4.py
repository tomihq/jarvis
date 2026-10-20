#!/usr/bin/env python3
"""Non-interactive smoke for phase 4 (coordinator + model routing)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace


def _msg(content: str):
    return SimpleNamespace(
        message=SimpleNamespace(content=content, tool_calls=None)
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-smoke4-"))
    os.environ["JARVIS_DATA_ROOT"] = str(tmp / "data")
    os.environ["JARVIS_CONFIG_ROOT"] = str(tmp / "config")
    os.environ["JARVIS_PROFILE"] = "smoke4"
    import config

    config.apply_profile("smoke4")
    config.ensure_dirs()

    from agents.llm_client import FakeLLMClient
    from agents.model_router import ModelRouter
    from agents.prompt_builder import CORE_PACK_IDS, ContextBuilder
    from agents.specialist import filter_safe_tools
    from state.jarvis_state import JarvisState
    from tools import plan_tools, specialist_tools
    from agents.agent import TOOLS

    assert "specialists" in CORE_PACK_IDS
    assert "plans" in CORE_PACK_IDS
    bundle = ContextBuilder().build("ask the coding agent about errors")
    assert "ask_specialist" in bundle.tool_names
    assert "run_job" in bundle.tool_names
    print("coordinator packs OK")

    safe = filter_safe_tools(TOOLS)
    assert "execute" not in safe and "spotify_play" not in safe
    print("sandbox allowlist OK")

    cfg = {
        "user_name": "Smoke",
        "models": {
            "coordinator": {"provider": "ollama", "model": config.MODEL},
            "specialists": {
                "code": {"provider": "fake", "model": "code-fake"},
                "research": {"provider": "ollama", "model": config.MODEL},
                "write": {"provider": "ollama", "model": config.MODEL},
            },
        },
    }
    fake_code = FakeLLMClient(
        responses=[_msg("Wrap errors with fmt.Errorf and percent-w.")]
    )
    router = ModelRouter(cfg, fake_clients={"code": fake_code})

    # http_chat without base_url → ollama fallback note
    cfg_http = {
        "models": {
            "specialists": {
                "research": {
                    "provider": "http_chat",
                    "model": "local-big",
                }
            }
        }
    }
    _ref, _client, note = ModelRouter(cfg_http).resolve_client("research")
    assert note and "base_url" in note
    print("http_chat missing base_url fallback OK")

    state = JarvisState.create(bind_session_history=False)
    specialist_tools.bind(
        cfg,
        tools=TOOLS,
        delayed_jobs=state.delayed_jobs,
        router=router,
    )
    plan_tools.bind(state.plans)

    out = specialist_tools.ask_specialist("code", "How do I wrap Go errors?")
    assert out["ok"] is True
    assert fake_code.calls[0]["model"] == "code-fake"
    assert "fmt.Errorf" in out["summary"]
    print("ask_specialist code→fake OK")

    job = specialist_tools.run_job(
        "research",
        "Summarize TCP briefly",
        delay_seconds=0,
    )
    assert job["ok"] and job["queued"]
    pending = state.delayed_jobs.list(status="pending")
    assert any(j.type == "specialist_job" for j in pending)
    print("run_job queued OK")

    plan = plan_tools.plan_create("Smoke plan")
    assert plan["ok"]
    print("plan_create OK")

    print(f"✓ smoke-phase-4 OK ({tmp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
