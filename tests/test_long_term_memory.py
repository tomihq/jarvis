"""Unit tests for LongTermMemory persistence and always_inject."""

from state.long_term_memory import LongTermMemory


def test_remember_and_persist(tmp_path):
    path = tmp_path / "long_term.json"
    mem = LongTermMemory(path)
    entry = mem.remember(
        "Prefer that Jarvis challenges technical decisions",
        kind="preference",
        tags=["style"],
        source="general",
        always_inject=True,
    )
    assert entry.id
    assert entry.always_inject

    other = LongTermMemory(path)
    listed = other.list(kind="preference")
    assert len(listed) == 1
    assert "challenges" in listed[0].content


def test_always_inject_context(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    mem.remember("Inject me", kind="preference", always_inject=True)
    mem.remember("Do not inject", kind="fact", always_inject=False)

    ctx = mem.always_inject_context()
    assert "Inject me" in ctx
    assert "Do not inject" not in ctx


def test_recall_substring(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    mem.remember(
        "LLM does not decide which private data Jarvis may receive",
        kind="decision",
        tags=["jarvis", "security"],
    )
    mem.remember("Home city is Buenos Aires", kind="fact")

    hits = mem.recall("private data", kind="decision")
    assert len(hits) == 1
    assert "private data" in hits[0].content.lower()

    by_tag = mem.list(tag="jarvis")
    assert len(by_tag) == 1
