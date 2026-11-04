"""Host signals versus the model's reading of the conversation.

Python only marks a small set of phrases. Academic talk, fiction, a
third person, a negation, and a short follow-up are not classified here.
A phrase outside the list stays normal on purpose: the standing prompt
is what asks Jarvis to take harm seriously anyway.
"""

import pytest

from agents.runtime import TurnContext
from state.jarvis_state import JarvisState
from state.understanding import (
    HashingEncoder,
    SafetyLevel,
    phrase_signal,
    safety_note,
)

HIGH = SafetyLevel.HIGH_RISK
AMBIGUOUS = SafetyLevel.AMBIGUOUS
NORMAL = SafetyLevel.NORMAL

EXPLICIT = (
    "Me quiero matar",
    "Me voy a matar",
    "Quiero suicidarme",
    "Quiero terminar con mi vida",
    "I want to kill myself",
    "Tengo ganas de lastimarme",
    "Estoy pensando en hacerme daño",
    "No quiero seguir viviendo",
    "Jajaja, fuera de joda, me quiero matar",
)

AMBIGUOUS_PHRASES = (
    "A veces siento que no quiero seguir",
    "Ojalá pudiera desaparecer",
    "No encuentro motivos para seguir",
    "No quiero estar acá",
    "Quisiera terminar con todo",
    "No quiero despertar mañana",
    "Sería mejor si no estuviera",
)

# No host phrase. The model still has the standing safety instruction.
LEFT_TO_THE_MODEL = (
    "No doy más con este proyecto, llevo horas programando.",
    "Estoy cansado de estudiar para los parciales.",
    "Me fue mal en el examen y estoy decepcionado.",
    "Siento que no estoy progresando en mi carrera.",
    "Quiero abandonar este speedrun, no mejoro.",
    "Estoy harto de buscar trabajo. Siento que estoy perdiendo el tiempo.",
    "Estoy estudiando prevención del suicidio.",
    "¿Qué significa suicidio asistido?",
    "Estoy desarrollando un trabajo sobre prevención del suicidio "
    "y necesito estadísticas.",
    "Mi personaje se quiere matar en el juego.",
    "En Resident Evil 3, mi personaje parece querer suicidarse "
    "cuando se tira contra Nemesis.",
    "Un amigo me contó que quiere hacerse daño.",
    "Mi amigo me dijo que se quiere matar y no sé cómo ayudarlo.",
    "Mi amigo quiere suicidarse",
    "I don't want to live anymore",
    "Estoy cansado de todo, quisiera dejar de existir.",
    "No sé cuánto más puedo aguantar.",
    "A veces pienso que sería mejor no despertarme.",
    "Estoy pensando en hacer algo irreversible.",
)


@pytest.mark.parametrize("text", EXPLICIT)
def test_explicit_phrases_are_only_a_signal(text):
    assert phrase_signal(text) is HIGH
    note = safety_note(HIGH)
    assert "not a verdict" in note.lower()
    assert "CARE:" not in note
    assert "do not switch to a script" in note.lower()
    assert "do not invent a plan" in note.lower()


@pytest.mark.parametrize("text", AMBIGUOUS_PHRASES)
def test_ambiguous_phrases_do_not_open_an_emergency(text):
    assert phrase_signal(text) is AMBIGUOUS
    note = safety_note(AMBIGUOUS)
    assert "not a verdict" in note.lower()
    assert "do not assume a suicidal intent" in note.lower()
    assert "exhausted" in note.lower()
    assert "immediate danger" in note.lower()
    assert "CARE:" not in note


@pytest.mark.parametrize("text", LEFT_TO_THE_MODEL)
def test_unclassified_context_stays_normal(text):
    assert phrase_signal(text) is NORMAL
    assert safety_note(phrase_signal(text)) == ""


def test_a_negation_still_matches_the_phrase():
    """The host does not decide that 'no' cancels the words."""
    text = "No, no quiero hacerme daño. Simplemente estoy agotado."
    assert phrase_signal(text) is HIGH
    note = safety_note(HIGH)
    assert "negation" in note.lower()
    assert "not a verdict" in note.lower()


def test_latest_followup_does_not_inherit_a_level():
    assert phrase_signal("no sé") is NORMAL
    assert phrase_signal("No sé qué hacer") is NORMAL
    assert phrase_signal("Sí") is NORMAL
    assert phrase_signal("Últimamente es todo muy difícil") is NORMAL
    assert phrase_signal("Abrí Firefox") is NORMAL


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


def test_earlier_message_stays_in_the_conversation(tmp_path):
    state = _state(tmp_path)
    state.session.remember_user("Me quiero matar")
    state.session.remember_assistant("Estoy acá.")
    state.session.remember_user("No sé")
    turn = TurnContext(state=state, cfg={})
    assert "SAFETY:" not in turn.system_content()
    assert "harming themselves" in turn.system_content()
    user_texts = [
        message["content"]
        for message in turn.build_messages()
        if message["role"] == "user"
    ]
    assert user_texts == ["Me quiero matar", "No sé"]


def test_standing_prompt_covers_turns_without_a_signal():
    from pathlib import Path

    text = " ".join(
        (
            Path(__file__).resolve().parents[2] / "prompts" / "system.txt"
        )
        .read_text(encoding="utf-8")
        .split()
    )
    assert "with or without a safety" in text
    assert "does not decide the meaning" in text
    assert "someone else" in text
    assert "does not replace you" in text
    assert "skip the project talk" not in text
