"""Grounding for fake long-term memory success claims."""

from agents.tool_grounding import MEMORY_RULE, default_grounding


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
    assert "what to remember" in (first.nudge or "").lower()


def test_failed_empty_remember_does_not_ground_success_claim(tmp_path):
    """Calling memory_remember with empty content must not authorize claims."""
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
    assert first.retry
    assert "memory" in (first.log or "")


def test_successful_remember_grounds_and_rewrites(tmp_path):
    from state.jarvis_state import JarvisState
    from tools import memory_tools

    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )
    grounding = default_grounding(set(MEMORY_RULE.tools))
    result = memory_tools.memory_remember(
        "Prefer short answers",
        kind="preference",
    )
    grounding.observe("memory_remember", result)

    verdict = grounding.review(
        "I've successfully remembered something with a fake id.",
        tools_used={"memory_remember"},
    )
    assert not verdict.retry
    assert "Prefer short answers" in verdict.answer
    assert "fake id" not in verdict.answer.lower()
