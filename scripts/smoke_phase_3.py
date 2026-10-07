#!/usr/bin/env python3
"""Non-interactive smoke for phase 3 (cognitive trust).

web_search citations + knowledge honesty + LLMClient — no skills, no voice.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-smoke3-"))
    os.environ["JARVIS_DATA_ROOT"] = str(tmp / "data")
    os.environ["JARVIS_CONFIG_ROOT"] = str(tmp / "config")
    os.environ["JARVIS_PROFILE"] = "smoke3"

    import config

    config.apply_profile("smoke3")
    config.ensure_dirs()

    from agents.llm_client import FakeLLMClient, coordinator_model_ref
    from agents.prompt_builder import ContextBuilder, CORE_PACK_IDS
    from agents.tool_grounding import default_grounding
    from tools.web_search import web_search

    assert "skills" not in CORE_PACK_IDS
    bundle = ContextBuilder().build("who won the oscar for best picture")
    assert "web_search" in bundle.tool_names
    assert "ACTIVE SKILLS" not in bundle.system_prompt
    assert "web_search" in bundle.system_prompt.lower() or "KNOWLEDGE" in bundle.system_prompt
    print("core packs: search, no skills OK")

    # web_search citable shape (network optional)
    try:
        result = web_search("OpenAI")
        assert "citations" in result
        assert "citation_hint" in result
        assert isinstance(result["citations"], list)
        print(f"web_search citations OK n={len(result['citations'])}")
    except Exception as exc:
        print(f"web_search skipped ({exc!r}) — empty-query contract")
        try:
            web_search("   ")
            raise AssertionError("empty query should raise")
        except ValueError:
            print("web_search empty-query contract OK")

    g = default_grounding({"web_search", "weather"})
    v = g.review(
        "According to the official docs it was released in 2012",
        tools_used=set(),
    )
    assert v.retry is True
    assert "web_search" in (v.nudge or "").lower()
    print("knowledge grounding nudge OK")

    v2 = g.review(
        "According to the official docs it was released in 2012",
        tools_used={"web_search"},
    )
    assert v2.retry is False
    print("with search, no nudge OK")

    cfg = config.default_config()
    ref = coordinator_model_ref(cfg, fallback=config.MODEL)
    assert ref.provider == "ollama"
    fake = FakeLLMClient(
        responses=[
            SimpleNamespace(
                message=SimpleNamespace(content="hi", tool_calls=None)
            )
        ]
    )
    out = fake.chat([{"role": "user", "content": "x"}], model=ref.model)
    assert out.message.content == "hi"
    assert fake.calls[0]["model"] == ref.model
    print("LLMClient / FakeLLMClient OK")

    print(f"✓ smoke-phase-3 OK ({tmp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
