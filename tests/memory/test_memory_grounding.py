"""Grounding for fake long-term memory success claims."""

from agents.tool_grounding import (
    MEMORY_ASK_FALLBACK,
    MEMORY_RULE,
    _user_asks_remember_without_content,
    default_grounding,
)


def test_vague_remember_user_phrases():
    """Live phrasing must count as intent-without-payload."""
    assert _user_asks_remember_without_content(
        "Hey Jarvis I need you to remember something"
    )
    assert _user_asks_remember_without_content(
        "remember something for me"
    )
    assert _user_asks_remember_without_content("guarda algo")
    assert not _user_asks_remember_without_content(
        "Remember that I prefer short answers"
    )
    assert not _user_asks_remember_without_content(
        "What time is it?"
    )


def test_vague_remember_ask_retries_then_forces_ask():
    """Model must not claim success when user never said WHAT."""
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="Hey Jarvis I need you to remember something",
    )
    first = grounding.review(
        "Got it — I'll remember that (None).",
        tools_used=set(),
    )
    assert first.retry
    assert "what" in (first.nudge or "").lower()

    second = grounding.review(
        "Got it — I'll remember that (None).",
        tools_used=set(),
    )
    assert not second.retry
    assert second.answer == MEMORY_ASK_FALLBACK


def test_vague_remember_keeps_model_clarify():
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="I need you to remember something",
    )
    ask = "What would you like me to remember?"
    verdict = grounding.review(ask, tools_used=set())
    assert verdict.answer == ask
    assert not verdict.retry


def test_claims_remembered_success():
    assert MEMORY_RULE.claims(
        "I've successfully remembered something for you."
    )
    assert MEMORY_RULE.claims(
        "The entry is stored in my memory with the ID 'abc'."
    )
    assert MEMORY_RULE.claims("Lo guardé en memoria.")
    assert not MEMORY_RULE.claims(
        "What would you like me to remember?"
    )
    assert not MEMORY_RULE.claims(
        "I'll keep that in mind."
    )
    assert not MEMORY_RULE.claims("What can I help with?")


def test_ungrounded_remember_claim_retries():
    grounding = default_grounding(set(MEMORY_RULE.tools))
    first = grounding.review(
        "I've successfully remembered something for you. "
        "The entry is stored with the ID 'a885d835'.",
        tools_used=set(),
    )
    assert first.retry
    nudge = (first.nudge or "").lower()
    assert "memory content" in nudge or "content is unknown" in nudge


def test_failed_empty_remember_does_not_ground_success_claim(tmp_path):
    """Calling memory_remember with empty content must force an ask."""
    from agents.tool_grounding import MEMORY_ASK_FALLBACK
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    result = memory_tools.memory_remember("", kind="fact")
    grounding.observe("memory_remember", result)

    first = grounding.review(
        "I've successfully remembered something for you.",
        tools_used={"memory_remember"},
    )
    assert first.answer == MEMORY_ASK_FALLBACK
    assert "placeholder" in (first.log or "") or "asking what" in (first.log or "")


def test_failed_placeholder_remember_forces_ask(tmp_path):
    """Live failure: filler 'something to remember' → host asks what to store."""
    from agents.tool_grounding import MEMORY_ASK_FALLBACK
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    result = memory_tools.memory_remember(
        "something to remember",
        kind="fact",
    )
    assert result["ok"] is False
    grounding.observe("memory_remember", result)

    verdict = grounding.review(
        "Got it — I'll remember that (something to remember).",
        tools_used={"memory_remember"},
    )
    assert not verdict.retry
    assert verdict.answer == MEMORY_ASK_FALLBACK
    assert "something to remember" not in verdict.answer


def test_meta_utterance_as_content_rejected_and_forces_ask(tmp_path):
    """Live failure: stored 'Jarvis, I need you to remember something'."""
    from agents.tool_grounding import MEMORY_ASK_FALLBACK
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="Jarvis I need you to remember something",
    )
    meta = "Jarvis, I need you to remember something"
    result = memory_tools.memory_remember(meta, kind="fact")
    assert result["ok"] is False
    grounding.observe("memory_remember", result)

    verdict = grounding.review(
        f"Got it — I'll remember that ({meta}).",
        tools_used={"memory_remember"},
    )
    assert not verdict.retry
    assert verdict.answer == MEMORY_ASK_FALLBACK
    assert meta not in verdict.answer
    assert memory_tools.memory_list()["count"] == 0


def test_vague_remember_ignores_bogus_confirmation(tmp_path):
    """If a write somehow confirmed on a vague ask, still force clarify."""
    from agents.tool_grounding import MEMORY_ASK_FALLBACK
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(
        pending=False,
        user_text="I need you to remember something",
    )
    # Simulate a confirmation that slipped past host (defense in depth).
    grounding.observe(
        "memory_remember",
        {
            "ok": True,
            "entry": {
                "content": "I need you to remember something",
                "id": "x",
            },
        },
    )
    verdict = grounding.review(
        "Got it — I'll remember that (I need you to remember something).",
        tools_used={"memory_remember"},
    )
    assert verdict.answer == MEMORY_ASK_FALLBACK
    # Host still blocks real writes of that shape.
    assert memory_tools.memory_remember(
        "I need you to remember something"
    )["ok"] is False


def test_placeholder_reject_keeps_model_ask_if_already_clarifying(tmp_path):
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.observe(
        "memory_remember",
        memory_tools.memory_remember("something to remember"),
    )
    ask = "What would you like me to remember?"
    verdict = grounding.review(ask, tools_used={"memory_remember"})
    assert verdict.answer == ask


def test_successful_remember_grounds_and_rewrites(tmp_path):
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    memory_tools.set_turn_user_text("I prefer short answers")
    try:
        result = memory_tools.memory_remember(
            "Prefer short answers",
            kind="preference",
        )
        assert result["ok"] is True
        grounding.observe("memory_remember", result)

        verdict = grounding.review(
            "I've successfully remembered something with a fake id.",
            tools_used={"memory_remember"},
        )
        assert not verdict.retry
        assert "Prefer short answers" in verdict.answer
        assert "fake id" not in verdict.answer.lower()
    finally:
        memory_tools.clear_turn_user_text()
