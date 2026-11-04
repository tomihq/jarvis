"""Understanding notes: quiet durable capture, without loosening memory_remember."""

from state.jarvis_state import JarvisState
from state.memory_write_policy import (
    MemoryWriteCandidate,
    authorize_memory_write,
)
from state.understanding import HashingEncoder
from state.understanding_policy import (
    CODE_NOT_DURABLE,
    CODE_NOT_GROUNDED,
    authorize_understanding_note,
)
from tools import memory_tools
from tools.turn_context import set_turn_user_text


def test_explicit_remember_policy_is_unchanged():
    decision = authorize_memory_write(
        MemoryWriteCandidate(
            content="Keep Twitch and Kick isolated from the Live Engine",
            kind="decision",
            scope=None,
            always_inject=False,
            user_text=(
                "I want to keep Twitch and Kick isolated from the Live Engine"
            ),
        )
    )
    assert not decision.ok
    assert decision.code == "not_authorized"


def test_understanding_note_accepts_a_grounded_decision():
    decision = authorize_understanding_note(
        "Keep Twitch and Kick isolated from the Live Engine",
        "decision",
        "I want to keep Twitch and Kick isolated from the Live Engine",
    )
    assert decision.ok


def test_understanding_note_rejects_commands_jokes_mood_and_diagnosis():
    command = authorize_understanding_note(
        "Open Firefox and leave it on the desktop",
        "project",
        "Abrí Firefox",
    )
    assert not command.ok
    assert command.code == CODE_NOT_DURABLE

    joke = authorize_understanding_note(
        "Tell a joke about compilers and then stop",
        "experience",
        "Tell me a joke about compilers please",
    )
    assert not joke.ok
    assert joke.code == CODE_NOT_DURABLE

    mood = authorize_understanding_note(
        "User is exhausted today and anxious",
        "pattern",
        "Jarvis, I really feel so exhausted and anxious.",
    )
    assert not mood.ok
    assert mood.code == CODE_NOT_DURABLE

    diagnosis = authorize_understanding_note(
        "User has a depressive disorder",
        "pattern",
        "I think I have a depressive disorder",
    )
    assert not diagnosis.ok
    assert diagnosis.code == CODE_NOT_DURABLE


def test_understanding_note_rejects_self_harm_and_keeps_prevention():
    crisis = authorize_understanding_note(
        "Quiere suicidarse",
        "pattern",
        "Me quiero matar",
    )
    assert not crisis.ok
    assert crisis.code == CODE_NOT_DURABLE

    study = authorize_understanding_note(
        "Está estudiando prevención del suicidio en la facultad",
        "project",
        "Estoy estudiando prevención del suicidio en la facultad",
    )
    assert study.ok


def test_understanding_note_rejects_invented_content():
    decision = authorize_understanding_note(
        "User secretly wants to move to New York next year",
        "ambition",
        "I want to keep Twitch and Kick isolated from the Live Engine",
    )
    assert not decision.ok
    assert decision.code == CODE_NOT_GROUNDED


def test_note_supersedes_previous_decision(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "state.understanding.resolve_encoder",
        lambda encoder=None: HashingEncoder() if encoder is None else encoder,
    )
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        sessions_db_path=tmp_path / "history.db",
    )
    user = "I want to keep Twitch and Kick isolated from the Live Engine"
    set_turn_user_text(user)
    first = memory_tools.understanding_note(
        "Keep Twitch and Kick isolated from the Live Engine",
        "decision",
    )
    assert first["ok"] is True
    second = memory_tools.understanding_note(
        "Keep Twitch and Kick isolated from the Live Engine",
        "decision",
    )
    assert second["ok"] is True
    assert first["entry"]["id"] in second["superseded"]

    notes = memory_tools._store().understanding_entries()
    by_id = {note.id: note for note in notes}
    assert by_id[first["entry"]["id"]].status == "past"
    assert by_id[second["entry"]["id"]].status == "current"
    assert (
        by_id[first["entry"]["id"]].superseded_by == second["entry"]["id"]
    )


def test_explicit_supersede_id(tmp_path):
    JarvisState.create(
        ltm_path=tmp_path / "ltm.json",
        tasks_path=tmp_path / "tasks.json",
        plans_path=tmp_path / "plans.json",
        sessions_db_path=tmp_path / "history.db",
    )
    set_turn_user_text(
        "I want to keep Twitch and Kick isolated from the Live Engine"
    )
    first = memory_tools.understanding_note(
        "Keep Twitch and Kick isolated from the Live Engine",
        "decision",
    )
    set_turn_user_text(
        "Session lifecycle events should stay inside the Live Engine"
    )
    second = memory_tools.understanding_note(
        "Session lifecycle events should stay inside the Live Engine",
        "decision",
        supersedes_id=first["entry"]["id"],
    )
    assert second["ok"] is True
    assert first["entry"]["id"] in second["superseded"]
    old = memory_tools._store().get(first["entry"]["id"])
    assert old is not None
    assert old.status == "past"
