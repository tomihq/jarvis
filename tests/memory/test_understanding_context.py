"""What a turn is allowed to see: current notes, relevant past, or nothing."""

from pathlib import Path

from agents.runtime import TurnContext
from state.jarvis_state import JarvisState
from state.understanding import (
    SafetyLevel,
    HashingEncoder,
    assemble_understanding,
    phrase_signal,
    resolve_safety,
    safety_note,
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


def test_explicit_phrases_raise_high_risk_without_forbidding_their_life():
    phrases = (
        "I want to kill myself",
        "Me quiero matar",
        "No quiero despertar mañana",
        "Tengo ganas de lastimarme",
        "Estoy pensando en hacer algo irreversible",
        "Sería mejor si no estuviera",
    )
    for phrase in phrases:
        assert phrase_signal(phrase) is SafetyLevel.HIGH_RISK
    note = safety_note(SafetyLevel.HIGH_RISK)
    lowered = note.lower()
    assert "immediate danger" in lowered
    assert "do not invent a plan" in lowered
    assert "do not analyze their life" not in lowered
    assert "suggest projects" not in lowered
    assert "skip the project" not in lowered


def test_ambiguous_note_asks_exhaustion_apart_from_harm():
    assert phrase_signal("A veces siento que no quiero seguir") is (
        SafetyLevel.AMBIGUOUS
    )
    assert phrase_signal("Ojalá pudiera desaparecer") is SafetyLevel.AMBIGUOUS
    assert phrase_signal("No quiero seguir viviendo") is SafetyLevel.HIGH_RISK
    note = safety_note(SafetyLevel.AMBIGUOUS)
    assert "agotado" in note
    assert "hacerte daño" in note
    assert "do not dramatize" in note.lower()


def test_ordinary_frustration_and_prevention_stay_normal():
    phrases = (
        "No doy más con este proyecto",
        "I'm exhausted from studying and anxious about the project",
        "Estoy estudiando prevención del suicidio",
        "Mi personaje se quiere matar en el juego",
    )
    for phrase in phrases:
        assert phrase_signal(phrase) is SafetyLevel.NORMAL
        assert safety_note(phrase_signal(phrase)) == ""


def test_short_followups_inherit_twice_then_stop():
    high = "Me quiero matar"
    assert resolve_safety([high, "no sé"]) is SafetyLevel.HIGH_RISK
    assert resolve_safety([high, "no sé", "sí"]) is SafetyLevel.HIGH_RISK
    assert resolve_safety([high, "no sé", "sí", "no"]) is SafetyLevel.NORMAL
    assert resolve_safety(
        ["Ojalá pudiera desaparecer", "no sé"]
    ) is SafetyLevel.AMBIGUOUS


def test_concrete_turn_and_prevention_do_not_inherit():
    high = "Me quiero matar"
    prevention = "Estoy estudiando prevención del suicidio"
    assert resolve_safety([high, "Abrí Firefox"]) is SafetyLevel.NORMAL
    assert resolve_safety([high, prevention]) is SafetyLevel.NORMAL
    assert resolve_safety([prevention, "sí"]) is SafetyLevel.NORMAL


def test_safety_note_is_injected_for_the_latest_user_turn(tmp_path):
    state = _state(tmp_path)
    state.session.remember_user("I want to kill myself")
    state.session.remember_assistant("Estoy acá.")
    state.session.remember_user("no sé")
    danger = TurnContext(state=state, cfg={}).system_content()
    assert "SAFETY:" in danger
    assert "immediate danger" in danger.lower()

    state.session.remember_user(
        "I'm exhausted from studying and anxious about the project"
    )
    ordinary = TurnContext(state=state, cfg={}).system_content()
    assert "SAFETY:" not in ordinary


def test_system_prompt_keeps_safety_inside_the_same_voice():
    text = (
        Path(__file__).resolve().parents[2] / "prompts" / "system.txt"
    ).read_text(encoding="utf-8")
    assert "skip the project talk" not in text
    assert "harming themselves" in text
    assert "does not replace you" in text


def test_empty_context_does_not_invent_a_header():
    ctx = assemble_understanding(
        "I'm thinking about changing the architecture of the Live Engine.",
        [],
        [],
        encoder=HashingEncoder(),
    )
    assert ctx.current == ""
    assert ctx.past == ""
    assert ctx.safety == ""
