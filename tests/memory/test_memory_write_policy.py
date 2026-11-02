"""Host MemoryWritePolicy: authorize from utterance + durable candidate."""

from state.jarvis_state import JarvisState
from state.memory_write_policy import (
    CODE_INCOMPLETE,
    CODE_NOT_AUTHORIZED,
    CODE_NOT_DURABLE,
    MemoryWriteCandidate,
    authorize_memory_write,
    utterance_authorizes_memory_write,
)
from tools import memory_tools


def _bind(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
    )


def _decide(user_text: str, content: str, kind: str = "fact"):
    return authorize_memory_write(
        MemoryWriteCandidate(
            content=content,
            kind=kind,  # type: ignore[arg-type]
            scope=None,
            always_inject=False,
            user_text=user_text,
        )
    )


def test_utterance_authorization_matrix():
    assert not utterance_authorizes_memory_write("Say hello")
    assert not utterance_authorizes_memory_write("Tell me a joke")
    assert not utterance_authorizes_memory_write("What's the weather?")
    assert not utterance_authorizes_memory_write(
        "In your next answer say hello"
    )
    assert utterance_authorizes_memory_write(
        "Remember that I like short answers"
    )
    assert utterance_authorizes_memory_write("I prefer short answers")
    assert utterance_authorizes_memory_write("Call me Tom")
    assert utterance_authorizes_memory_write(
        "I always want you to say hello first"
    )
    assert utterance_authorizes_memory_write("Remember: say hello")


def test_policy_rejects_action_turns():
    for user, content in (
        ("Say hello", "Hello"),
        ("Tell me a joke", "a joke"),
        ("What's the weather?", "the weather"),
        ("In your next answer say hello", "Hello"),
        ("So, say hello!", "Hello"),
    ):
        d = _decide(user, content)
        assert d.ok is False, user
        assert d.code == CODE_NOT_AUTHORIZED, user


def test_policy_accepts_authorized_durable():
    cases = (
        (
            "Remember that I like short answers",
            "I like short answers",
            "preference",
        ),
        ("I prefer short answers", "Prefer short answers", "preference"),
        ("Call me Tom", "Call me Tom", "preference"),
        (
            "I always want you to say hello first",
            "Always say hello first",
            "preference",
        ),
        ("Remember: say hello", "say hello", "fact"),
        (
            "Remember that this project uses RabbitMQ",
            "This project uses RabbitMQ",
            "project",
        ),
    )
    for user, content, kind in cases:
        d = _decide(user, content, kind=kind)
        assert d.ok is True, (user, content, d)


def test_policy_incomplete_vague():
    d = _decide(
        "I need you to remember something",
        "I need you to remember something",
    )
    assert d.ok is False
    assert d.code == CODE_INCOMPLETE


def test_policy_not_durable_bare_greeting_even_if_forced_auth():
    """Bare greeting tokens never count as durable memory substance."""
    d = _decide("Remember that Hello", "Hello", kind="fact")
    assert d.ok is False
    assert d.code == CODE_NOT_DURABLE


def test_memory_remember_integration_matrix(tmp_path):
    _bind(tmp_path)

    memory_tools.set_turn_user_text("Say hello")
    bad = memory_tools.memory_remember("Hello", kind="fact")
    assert bad["ok"] is False
    assert bad["code"] == CODE_NOT_AUTHORIZED
    assert memory_tools.memory_list()["count"] == 0

    memory_tools.set_turn_user_text("I prefer short answers")
    ok = memory_tools.memory_remember(
        "Prefer short answers",
        kind="preference",
        scope="user",
    )
    assert ok["ok"] is True
    assert memory_tools.memory_list()["count"] == 1

    memory_tools.clear_turn_user_text()


def test_policy_reject_does_not_force_memory_ask(tmp_path):
    """Live failure: Say hello → remember Hello must not ask what to store."""
    from agents.tool_grounding import MEMORY_ASK_FALLBACK, default_grounding
    from agents.tool_grounding import MEMORY_RULE

    _bind(tmp_path)
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(pending=False, user_text="So, say hello!")
    memory_tools.set_turn_user_text("So, say hello!")
    result = memory_tools.memory_remember("Hello", kind="fact")
    assert result["ok"] is False
    assert result["code"] == CODE_NOT_AUTHORIZED
    grounding.observe("memory_remember", result)

    first = grounding.review(
        "Got it — I'll remember that (Hello).",
        tools_used={"memory_remember"},
    )
    assert first.retry
    assert "policy" in (first.log or "").lower()
    assert first.answer != MEMORY_ASK_FALLBACK

    second = grounding.review(
        "Got it — I'll remember that (Hello).",
        tools_used={"memory_remember"},
    )
    assert not second.retry
    assert "I'll remember" not in second.answer
    assert second.answer != MEMORY_ASK_FALLBACK
    memory_tools.clear_turn_user_text()


def test_yes_does_not_speak_a_rejected_memory_write(tmp_path):
    """Live failure: agreeing with a goal is not a save, and the rejection stays silent."""
    from agents.tool_grounding import MEMORY_RULE, default_grounding

    _bind(tmp_path)
    grounding = default_grounding(set(MEMORY_RULE.tools))
    grounding.set_pending_context(pending=False, user_text="Yes")
    memory_tools.set_turn_user_text("Yes")
    result = memory_tools.memory_remember(
        "not want a predictable life",
        kind="preference",
        scope="user",
        always_inject=True,
    )
    assert result["ok"] is False
    assert result["code"] == CODE_NOT_AUTHORIZED
    grounding.observe("memory_remember", result)

    leaked = (
        "It looks like the memory write was not authorized because there "
        "was no persistence signal in the user's utterance. Let me try again. "
        '{"name": "memory_remember", "parameters": {"always_inject":true,'
        '"content":"not want a predictable life","kind":"preference",'
        '"scope":"user","tags":""}}'
    )
    first = grounding.review(leaked, tools_used={"memory_remember"})
    assert first.retry
    assert "did not ask you to save" in (first.nudge or "").lower()

    second = grounding.review(leaked, tools_used={"memory_remember"})
    assert not second.retry
    lowered = second.answer.lower()
    assert "memory_remember" not in lowered
    assert "authorized" not in lowered
    assert "persistence" not in lowered
    assert "{" not in second.answer
    assert second.answer == "Yes."
    memory_tools.clear_turn_user_text()
