from features.ui.events import bus
from tools import scene as scene_api


def test_scene_spawn_emits_expected_ws_shape():
    received = []

    def listener(event):
        received.append(event)

    unsub = bus.subscribe(listener)
    try:
        result = scene_api.scene_spawn(
            "cube",
            interactive=True,
            x=40,
            y=60,
            object_id="cube-test-1",
        )
    finally:
        unsub()

    assert result["ok"] is True
    event = result["event"]
    assert event["type"] == "scene"
    assert event["action"] == "spawn"
    assert event["objectType"] == "cube"
    assert event["id"] == "cube-test-1"
    assert event["interactive"] is True
    assert event["position"] == {"x": 40.0, "y": 60.0}

    matching = [e for e in received if e.get("type") == "scene"]
    assert matching
    assert matching[-1]["action"] == "spawn"
    assert matching[-1]["objectType"] == "cube"


def test_scene_spawn_rejects_unknown_type():
    result = scene_api.scene_spawn("earth")
    assert result["ok"] is False
    assert "Unknown" in result["error"]


def test_scene_spawn_rectangle_alias_omits_position_for_center():
    result = scene_api.scene_spawn("rectangle", object_id="rect-1")
    assert result["ok"] is True
    event = result["event"]
    assert event["objectType"] == "cube"
    assert event["id"] == "rect-1"
    assert "position" not in event


def test_scene_remove_emits_remove_action():
    received = []
    unsub = bus.subscribe(lambda e: received.append(e))
    try:
        result = scene_api.scene_remove("cube-test-1")
    finally:
        unsub()

    assert result["ok"] is True
    assert result["event"]["action"] == "remove"
    assert result["event"]["id"] == "cube-test-1"
    assert any(e.get("action") == "remove" for e in received)


def test_scene_update_emits_metadata_only():
    result = scene_api.scene_update("cube-test-1", interactive=False, label="BOX")
    assert result["ok"] is True
    event = result["event"]
    assert event["action"] == "update"
    assert event["interactive"] is False
    assert event["metadata"] == {"label": "BOX"}
    assert "position" not in event
