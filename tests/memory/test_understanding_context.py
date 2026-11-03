"""What a turn is allowed to see: current notes, relevant past, or nothing."""

from agents.runtime import TurnContext
from state.jarvis_state import JarvisState
from state.understanding import (
    CRISIS_NOTE,
    HashingEncoder,
    assemble_understanding,
    crisis_instruction,
)

_DECISION = "Keep Twitch and Kick isolated from the Live Engine"
_QUERY = "I'm thinking about changing the architecture of the Live Engine."
_EARLIER = (
    "I want to keep Twitch and Kick integrations isolated from the "
    "Live Engine. We designed the original event ingestion architecture."
)


def _state(tmp_path):
    state = JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        sessions_db_path=tmp_path / "history.db",
    )
    index = getattr(state.session, "_episode_index", None)
    assert index is not None
    index._encoder = HashingEncoder()
    return state


def test_command_does_not_pull_biography_or_architecture(tmp_path):
    state = _state(tmp_path)
    state.long_term.remember(
        _DECISION,
        kind="decision",
        theme="decision",
        scope="memory",
    )
    state.long_term.remember(
        "Wants to build meaningful things and keep learning",
        kind="preference",
        theme="ambition",
        scope="user",
    )
    state.session.remember_user("Abrí Firefox")
    text = TurnContext(state=state, cfg={}).system_content()
    assert "[current/" not in text
    # "Twitch" also appears in browser instructions. The stored decision
    # and the biography must still stay out of a plain open-app command.
    assert _DECISION not in text
    assert "Live Engine" not in text
    assert "build meaningful things" not in text


def test_architecture_turn_sees_current_decision_and_episode(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "state.understanding.resolve_encoder",
        lambda encoder=None: encoder if encoder is not None else HashingEncoder(),
    )
    state = _state(tmp_path)
    state.long_term.remember(
        _DECISION,
        kind="decision",
        theme="decision",
        scope="memory",
    )
    retired = state.long_term.remember(
        "Use a centralized scheduler for Live Engine ingestion",
        kind="decision",
        theme="decision",
        scope="memory",
    )
    state.long_term.mark_past(retired.id)
    state.session.remember_user(_EARLIER)
    state.session.remember_assistant(
        "I still think that isolation was the right decision."
    )
    state.session.remember_user(_QUERY)

    text = TurnContext(state=state, cfg={}).system_content()
    assert "Current understanding (still true" in text
    assert _DECISION in text
    assert "[past/decision]" in text
    assert "centralized scheduler" in text
    assert "Twitch and Kick" in text
    assert "[current/decision]" in text
    # The retired decision is not presented as what is still true.
    current, _, past = text.partition(
        "Relevant past (only what is listed here"
    )
    assert "centralized scheduler" not in current
    assert "[current/decision]" in current
    assert "centralized scheduler" in past


def test_crisis_note_is_only_for_immediate_danger(tmp_path):
    assert crisis_instruction("I want to kill myself") == CRISIS_NOTE
    assert crisis_instruction(
        "I'm exhausted from studying and anxious about the project"
    ) == ""
    assert "killing me" not in CRISIS_NOTE

    state = _state(tmp_path)
    state.session.remember_user("I want to kill myself")
    danger = TurnContext(state=state, cfg={}).system_content()
    assert "CARE:" in danger

    state.session.remember_user(
        "I'm exhausted from studying and anxious about the project"
    )
    ordinary = TurnContext(state=state, cfg={}).system_content()
    # The care note was cached on the previous TurnContext, not this one.
    assert "CARE:" not in ordinary


def test_empty_context_does_not_invent_a_header():
    ctx = assemble_understanding(
        "I'm thinking about changing the architecture of the Live Engine.",
        [],
        [],
        encoder=HashingEncoder(),
    )
    assert ctx.current == ""
    assert ctx.past == ""
    assert ctx.crisis == ""
