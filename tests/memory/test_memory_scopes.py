"""USER vs MEMORY scope + learn-with-me blurb."""

from state.long_term_memory import LongTermMemory
from state.models import MemoryEntry, migrate_memory_scope


def test_preference_defaults_to_user_scope(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    e = mem.remember("Be brief", kind="preference", always_inject=True)
    assert e.scope == "user"
    fact = mem.remember("Uses Linux", kind="fact")
    assert fact.scope == "memory"


def test_migrate_legacy_json_scope(tmp_path):
    assert migrate_memory_scope({"kind": "preference"}) == "user"
    assert migrate_memory_scope({"kind": "fact"}) == "memory"
    assert migrate_memory_scope({"kind": "fact", "scope": "user"}) == "user"

    path = tmp_path / "ltm.json"
    path.write_text(
        '{"entries":[{"id":"1","kind":"preference","content":"old pref",'
        '"tags":[],"source":"t","created_at":"2020-01-01T00:00:00+00:00",'
        '"always_inject":true}]}',
        encoding="utf-8",
    )
    mem = LongTermMemory(path)
    assert mem.list()[0].scope == "user"


def test_always_inject_prefers_user(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    mem.remember(
        "user-pref",
        kind="preference",
        scope="user",
        always_inject=True,
    )
    mem.remember(
        "mem-fact",
        kind="fact",
        scope="memory",
        always_inject=True,
    )
    ctx = mem.always_inject_context()
    assert ctx.index("user-pref") < ctx.index("mem-fact")


def test_learn_with_me_blurb(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    assert "USER memory is still light" in mem.learn_with_me_blurb()
    mem.remember("a", kind="preference", always_inject=True)
    mem.remember("b", kind="preference", always_inject=True)
    assert mem.learn_with_me_blurb() == ""


def test_replace_and_remove(tmp_path):
    mem = LongTermMemory(tmp_path / "ltm.json")
    mem.remember("prefer long answers", kind="preference", scope="user")
    updated = mem.replace_substring("long", "short", scope="user")
    assert len(updated) == 1
    assert "short" in updated[0].content
    removed = mem.remove_by_substring("short", scope="user")
    assert len(removed) == 1
    assert mem.list(scope="user") == []
