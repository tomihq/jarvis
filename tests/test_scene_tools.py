from features.ui.events import bus
from tools import scene as scene_api


def test_scene_spawn_rejects_generic_shapes():
    for kind in ("cube", "rectangle", "rect"):
        result = scene_api.scene_spawn(kind)
        assert result["ok"] is False
        assert "Generic shapes" in result["error"]


def test_scene_spawn_rejects_unknown_type():
    result = scene_api.scene_spawn("earth")
    assert result["ok"] is False
    assert "Unknown" in result["error"]


def test_scene_spawn_rejects_empty_type():
    result = scene_api.scene_spawn("")
    assert result["ok"] is False


def test_scene_remove_emits_remove_action():
    received = []
    unsub = bus.subscribe(lambda e: received.append(e))
    try:
        result = scene_api.scene_remove("widget-test-1")
    finally:
        unsub()

    assert result["ok"] is True
    assert result["event"]["action"] == "remove"
    assert result["event"]["id"] == "widget-test-1"
    assert any(e.get("action") == "remove" for e in received)


def test_scene_update_emits_metadata_only():
    result = scene_api.scene_update("widget-test-1", interactive=False, label="BOX")
    assert result["ok"] is True
    event = result["event"]
    assert event["action"] == "update"
    assert event["interactive"] is False
    assert event["metadata"] == {"label": "BOX"}
    assert "position" not in event


def test_scene_spawn_emits_widget_by_default():
    received = []
    unsub = bus.subscribe(lambda e: received.append(e))
    try:
        result = scene_api.scene_spawn(
            "widget",
            interactive=True,
            object_id="widget-1",
        )
    finally:
        unsub()

    assert result["ok"] is True
    event = result["event"]
    assert event["type"] == "scene"
    assert event["action"] == "spawn"
    assert event["objectType"] == "widget"
    assert event["id"] == "widget-1"
    assert "position" not in event
    assert any(e.get("objectType") == "widget" for e in received)


def test_scene_spawn_emits_when_type_registered(monkeypatch):
    """Pipeline stays ready: registering a type makes spawn work again."""
    monkeypatch.setattr(
        scene_api,
        "KNOWN_OBJECT_TYPES",
        frozenset({"widget", "pepe"}),
    )
    received = []
    unsub = bus.subscribe(lambda e: received.append(e))
    try:
        result = scene_api.scene_spawn(
            "pepe",
            interactive=True,
            object_id="pepe-1",
        )
    finally:
        unsub()

    assert result["ok"] is True
    event = result["event"]
    assert event["objectType"] == "pepe"
    assert event["id"] == "pepe-1"
