"""StoreGate: small talk must not pay the 8B extractor; store queries must.

Live regression: "I'm fine thanks" / "Ok" each spent ~1.5s in the extractor
before the coordinator even started.
"""

from __future__ import annotations

import pytest

from agents.store_gate import STORE_GATE_THRESHOLD, AlwaysRunGate, StoreGate


@pytest.fixture(scope="module")
def gate() -> StoreGate:
    return StoreGate()


# Plain conversation / commands: the extractor always answered "general".
SKIP = [
    "I'm fine thanks",
    "Ok",
    "hello",
    "Hey Jarvis",
    "Why I annot trust you?",
    "what's the weather like",
    "play david guetta",
    "open firefox",
    "tell me a joke",
    "what's 2+2",
    "say hi briefly",
    "who won the 2022 world cup",
    "turn the volume up",
    "how are you bro?",
    "thanks",
    "yes",
    "no",
    "good morning",
    "be concise",
    "Play the last Resident Evil Movie (2026) on Stremio at my TV",
    "can you help me write an email",
]

# Store reads / deletes the extractor exists for (plus ellipsis follow-ups).
RUN = [
    "Show my reminders",
    "Remove every of these except Talk to Claude",
    "what have I got coming up?",
    "anything scheduled for tomorrow?",
    "what did I tell you to remember",
    "what do you know about my preferences",
    "what did we agree on yesterday about the API",
    "tengo algo pendiente?",
    "cancel them all",
    "delete all of them except the dentist one",
    "wipe my reminders",
    "what's on my plate",
    "list everything you remember",
    "qué tenemos para hoy",
    "forget everything about me",
]


# Creates that *name* the domain ("task", "reminder"): the vocabulary booster
# used to force the extractor, which then misread one as list_tasks — the
# user heard "No changes were made to the tasks" instead of a proposal.
CREATE_SKIP = [
    (
        "I'm fine, create a task to hang out with Thomy tomorrow night. "
        "We're going to cinema"
    ),
    "create a task to hang out with Thomy tomorrow night",
    'I\'d like to add a new one. Could you add: "See Resident Evil with '
    'Thomy" at tomorrow night?',
]


@pytest.mark.parametrize("text", SKIP)
def test_small_talk_skips_extractor(gate: StoreGate, text: str):
    assert gate.might_be_store_query(text) is False, gate.score(text)


@pytest.mark.parametrize("text", CREATE_SKIP)
def test_create_requests_skip_extractor(gate: StoreGate, text: str):
    assert gate.might_be_store_query(text) is False, gate._scores(text)


def test_store_queries_naming_the_domain_still_run(gate: StoreGate):
    for text in (
        "what tasks do I have",
        "show my pending tasks",
        "Tell my pending reminders",
        "do I have a task about the cinema",
    ):
        assert gate.might_be_store_query(text) is True, gate._scores(text)


@pytest.mark.parametrize("text", RUN)
def test_store_queries_run_extractor(gate: StoreGate, text: str):
    assert gate.might_be_store_query(text) is True, gate.score(text)


def test_margin_between_classes(gate: StoreGate):
    """Keep a visible gap around the threshold so drift shows up here first."""
    worst_skip = max(gate.score(t)[0] for t in SKIP)
    worst_run = min(gate.score(t)[0] for t in RUN)
    assert worst_skip < STORE_GATE_THRESHOLD <= worst_run


def test_domain_vocabulary_always_runs_extractor(gate: StoreGate):
    # Recall booster: naming the domain is enough, regardless of phrasing.
    assert gate.might_be_store_query("reminder?") is True
    assert gate.might_be_store_query("¿recordatorios?") is True
    assert gate.might_be_store_query("") is False
    assert gate.might_be_store_query("   ") is False


def test_encoder_failure_falls_open():
    class _Broken:
        def encode(self, *a, **k):
            raise RuntimeError("no encoder")

    assert StoreGate(encoder=_Broken()).might_be_store_query("hello") is True


def test_always_run_gate_compat():
    assert AlwaysRunGate().might_be_store_query("hello") is True
    assert AlwaysRunGate().might_be_store_query("") is False
