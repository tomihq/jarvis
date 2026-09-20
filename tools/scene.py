"""HUD scene tools: spawn / remove / update metadata only.

Hand grab/move/release stays in the frontend InteractionEngine.

Register new interactive HUD object types in KNOWN_OBJECT_TYPES as they ship.
Generic shapes (cube / rectangle) are not spawnable.
"""

from __future__ import annotations

import uuid
from typing import Any

from features.ui.events import bus

# Product types Jarvis may spawn. Add entries as HUD widgets ship.
KNOWN_OBJECT_TYPES: frozenset[str] = frozenset({"widget"})

_BLOCKED_GENERIC = frozenset({"cube", "rectangle", "rect"})


def scene_spawn(
    object_type: str,
    interactive: bool = True,
    x: float | None = None,
    y: float | None = None,
    object_id: str | None = None,
) -> dict[str, Any]:
    """
    Spawn an interactive object on the Jarvis HUD scene.

    Omit x/y to spawn centered on the HUD. Do not use this to move or rotate
    objects — hand interaction owns that.

    Args:
        object_type: Registered HUD object kind (see KNOWN_OBJECT_TYPES).
        interactive: Whether hand gestures can grab/move it (default True).
        x: Optional initial X position in scene pixels (omit with y for center).
        y: Optional initial Y position in scene pixels (omit with x for center).
        object_id: Optional stable id; generated if omitted.
    """
    kind = (object_type or "").strip().lower()
    if not kind:
        return {"ok": False, "error": "object_type is required"}
    if kind in _BLOCKED_GENERIC:
        return {
            "ok": False,
            "error": "Generic shapes (cube/rectangle) are not available",
        }
    if kind not in KNOWN_OBJECT_TYPES:
        supported = sorted(KNOWN_OBJECT_TYPES) or ["(none registered yet)"]
        return {
            "ok": False,
            "error": f"Unknown object_type '{object_type}'. Supported: {supported}",
        }

    oid = object_id or f"{kind}-{uuid.uuid4().hex[:8]}"
    payload: dict[str, Any] = {
        "objectType": kind,
        "id": oid,
        "interactive": bool(interactive),
    }
    if x is not None or y is not None:
        payload["position"] = {
            "x": float(x if x is not None else 80),
            "y": float(y if y is not None else 80),
        }
    # No position → HUD centers the object in #scene-root.

    event = bus.emit_scene("spawn", **payload)
    return {"ok": True, "event": event}


def scene_remove(object_id: str) -> dict[str, Any]:
    """
    Remove a HUD scene object by id.

    Args:
        object_id: Id returned by scene_spawn (or a known object id).
    """
    if not object_id or not str(object_id).strip():
        return {"ok": False, "error": "object_id is required"}
    event = bus.emit_scene("remove", id=str(object_id).strip())
    return {"ok": True, "event": event}


def scene_update(
    object_id: str,
    interactive: bool | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    """
    Update HUD scene object metadata (not position).

    Args:
        object_id: Target object id.
        interactive: Optional new interactive flag.
        label: Optional display label stored in metadata.
    """
    if not object_id or not str(object_id).strip():
        return {"ok": False, "error": "object_id is required"}

    payload: dict[str, Any] = {"id": str(object_id).strip()}
    if interactive is not None:
        payload["interactive"] = bool(interactive)
    if label is not None:
        payload["metadata"] = {"label": label}

    if "interactive" not in payload and "metadata" not in payload:
        return {"ok": False, "error": "Provide interactive and/or label to update"}

    event = bus.emit_scene("update", **payload)
    return {"ok": True, "event": event}


def scene_reset_layout() -> dict[str, Any]:
    """
    Restore the HUD canvas to its initial column layout.

    Clears free-drag / resize persistence and puts widgets back where they
    were on cold start. Does not go through the LLM — voice router only.
    """
    event = bus.emit_scene("reset_layout")
    return {"ok": True, "event": event}
