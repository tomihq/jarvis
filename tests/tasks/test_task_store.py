"""Unit tests for TaskStore CRUD and language-agnostic find."""

from state.task_store import TaskStore


def test_create_list_complete(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    a = store.create("Pasar clase de Sistemas Operativos #1", tags=["so"])
    b = store.create("Pasar clase de Álgebra Lineal #1", tags=["algebra"])

    open_tasks = store.list(status="open")
    assert len(open_tasks) == 2

    done = store.complete(b.id)
    assert done is not None
    assert done.status == "done"
    assert done.completed_at

    assert len(store.list(status="open")) == 1
    assert store.get(a.id).title.startswith("Pasar clase de Sistemas")

    other = TaskStore(tmp_path / "tasks.json")
    assert len(other.list(status="open")) == 1
    assert len(other.list(status="done")) == 1


def test_create_many(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    created = store.create_many(
        [
            "Pasar clase de Sistemas Operativos #1",
            "Pasar clase de Sistemas Operativos #2",
            "Pasar clase de Álgebra Lineal #1",
            "Pasar clase de Álgebra Lineal #2",
        ],
        source="general",
    )
    assert len(created) == 4
    assert len(store.list(status="open")) == 4


def test_find_title_contains_one(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.create("Pasar clase de Sistemas Operativos #1")
    store.create("Pasar clase de Álgebra Lineal #1")
    store.create("Pasar clase de Álgebra Lineal #2")

    hits = store.find(title_contains="álgebra lineal #1")
    assert len(hits) == 1
    assert "Álgebra Lineal #1" in hits[0].title


def test_find_title_contains_many(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.create("Pasar clase de Álgebra Lineal #1")
    store.create("Pasar clase de Álgebra Lineal #2")

    hits = store.find(title_contains="álgebra lineal")
    assert len(hits) == 2


def test_find_by_tag(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.create("SO #1", tags=["so"])
    store.create("Álgebra #1", tags=["algebra"])

    hits = store.find(tag="algebra")
    assert len(hits) == 1
    assert hits[0].title == "Álgebra #1"


def test_find_none(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    store.create("Comprar leche")
    assert store.find(title_contains="topología") == []


def test_find_does_not_interpret_language(tmp_path):
    """Spoken phrases are not resolved by the store — only substrings."""
    store = TaskStore(tmp_path / "tasks.json")
    store.create("Pasar clase de Álgebra Lineal #1")
    store.create("Pasar clase de Álgebra Lineal #2")

    # Full spoken utterance is not a substring of either title.
    assert store.find(title_contains="última clase de álgebra lineal") == []
