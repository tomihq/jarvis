import { HAND_EVENT_TYPES } from "./hand_input.js";

/**
 * Thin HandEvent interpreter → SceneObject geometry.
 *
 * Protocol (hand_gesture / hand_canvas):
 *   pinch.start  → if no owner: hit-test → grab
 *   hand.move    → if owner: translate by delta
 *   resize.start → if owner grabbed: latch nearest corner
 *   resize.move  → corner follows helper position
 *   resize.end / pinch.end(owner|helper) → end resize;
 *                  pinch.end(owner) also releases grab
 *   onRelease / onScale (optional) fire when geometry settles
 *
 * No gesture detection here — only consume events.
 */
export class InteractionEngine {
  /**
   * @param {object} opts
   * @param {import('./hand_input.js').HandInput} opts.handInput
   * @param {import('./scene.js').Scene} opts.scene
   * @param {import('./hand_pointer.js').HandPointer | null} [opts.pointer]
   */
  constructor({ handInput, scene, pointer = null }) {
    if (!handInput || typeof handInput.onEvent !== "function") {
      throw new Error("InteractionEngine requires handInput with onEvent");
    }
    if (!scene) {
      throw new Error("InteractionEngine requires scene");
    }
    this._scene = scene;
    this._pointer = pointer;
    /** @type {{ handId: string, objectId: string } | null} */
    this.grabState = null;
    /** @type {{ ownerHandId: string, helperHandId: string, objectId: string, corner: string } | null} */
    this.resizeState = null;
    /** @type {string | null} */
    this.hoverObjectId = null;
    this._unsubscribe = handInput.onEvent((e) => this._onHandEvent(e));
  }

  dispose() {
    this._unsubscribe?.();
    this._unsubscribe = null;
    this._setHover(null);
    this.resizeState = null;
    this.grabState = null;
    this._pointer?.hide?.();
  }

  /** @param {import('./hand_input.js').HandEvent} event */
  _onHandEvent(event) {
    switch (event.type) {
      case HAND_EVENT_TYPES.PINCH_START:
        this._pinchStart(event);
        break;
      case HAND_EVENT_TYPES.PINCH_END:
        this._pinchEnd(event);
        break;
      case HAND_EVENT_TYPES.MOVE:
        this._move(event);
        break;
      case HAND_EVENT_TYPES.RESIZE_START:
        this._resizeStart(event);
        break;
      case HAND_EVENT_TYPES.RESIZE_MOVE:
        this._resizeMove(event);
        break;
      case HAND_EVENT_TYPES.RESIZE_END:
        this._resizeEnd(event);
        break;
      case HAND_EVENT_TYPES.ROTATE:
      default:
        break;
    }
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchStart(event) {
    this._pointerAt(event.position);
    if (this.grabState) return; // owner locked; wait for resize.*

    const hit = this._hitTest(event.position);
    if (!hit) return;

    this.grabState = { handId: event.handId, objectId: hit.id };
    hit.grabbed = true;
    hit.render();
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchEnd(event) {
    const wasResizing =
      this.resizeState &&
      (event.handId === this.resizeState.ownerHandId ||
        event.handId === this.resizeState.helperHandId);
    const resizedObj = wasResizing
      ? this._scene.get(this.resizeState.objectId)
      : null;

    if (wasResizing) {
      this.resizeState = null;
      // Helper pinch-end ends resize without releasing the owner grab.
      if (resizedObj && (!this.grabState || this.grabState.handId !== event.handId)) {
        this._notify(resizedObj, "onScale");
      }
    }

    this._pointerAt(event.position);

    if (!this.grabState || this.grabState.handId !== event.handId) return;

    const obj = this._scene.get(this.grabState.objectId);
    this.grabState = null;
    this.resizeState = null;
    if (obj) {
      obj.grabbed = false;
      obj.render();
      this._notify(obj, "onRelease");
    }
  }

  /** @param {import('./hand_input.js').HandMoveEvent} event */
  _move(event) {
    this._pointerAt(event.position);

    if (!this.grabState || this.grabState.handId !== event.handId) return;

    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) {
      this.grabState = null;
      this.resizeState = null;
      return;
    }
    obj.position = {
      x: obj.position.x + (event.delta?.x ?? 0),
      y: obj.position.y + (event.delta?.y ?? 0),
    };
    obj.render();
  }

  /** @param {import('./hand_input.js').ResizeStartEvent} event */
  _resizeStart(event) {
    if (!this.grabState || this.grabState.handId !== event.ownerHandId) return;
    if (this.resizeState) return;

    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) return;

    this.resizeState = {
      ownerHandId: event.ownerHandId,
      helperHandId: event.helperHandId,
      objectId: obj.id,
      corner: obj.nearestCorner(event.position),
    };
    this._pointerAt(event.position);
  }

  /** @param {import('./hand_input.js').ResizeMoveEvent} event */
  _resizeMove(event) {
    if (!this.resizeState) return;
    if (
      this.resizeState.ownerHandId !== event.ownerHandId ||
      this.resizeState.helperHandId !== event.helperHandId
    ) {
      return;
    }
    const obj = this._scene.get(this.resizeState.objectId);
    if (!obj) {
      this.resizeState = null;
      return;
    }
    obj.resizeFromCorner(this.resizeState.corner, event.position);
    obj.render();
    this._pointerAt(event.position);
  }

  /** @param {import('./hand_input.js').ResizeEndEvent} event */
  _resizeEnd(event) {
    if (!this.resizeState) return;
    if (
      this.resizeState.ownerHandId !== event.ownerHandId ||
      this.resizeState.helperHandId !== event.helperHandId
    ) {
      return;
    }
    const obj = this._scene.get(this.resizeState.objectId);
    this.resizeState = null;
    if (obj) this._notify(obj, "onScale");
  }

  /**
   * Optional layout hooks (e.g. localStorage persist from bootstrap).
   * @param {import('./scene_object.js').SceneObject} obj
   * @param {"onRelease" | "onScale"} hook
   */
  _notify(obj, hook) {
    const fn = obj?.[hook];
    if (typeof fn === "function") {
      try {
        fn(obj);
      } catch (err) {
        console.warn(`[scene] ${hook} failed:`, err?.message || err);
      }
    }
  }

  /** @param {{ x: number, y: number }} point */
  _pointerAt(point) {
    this._setHover(this._hitTest(point)?.id ?? null);
    this._pointer?.setPosition?.(point, {
      hovering: Boolean(this.hoverObjectId),
      grabbing: Boolean(this.grabState),
    });
  }

  /** @param {string | null} id */
  _setHover(id) {
    if (id === this.hoverObjectId) return;
    if (this.hoverObjectId) {
      const prev = this._scene.get(this.hoverObjectId);
      if (prev) {
        prev.hovered = false;
        prev.render();
      }
    }
    this.hoverObjectId = id;
    if (id) {
      const next = this._scene.get(id);
      if (next) {
        next.hovered = true;
        next.render();
      }
    }
  }

  /** @param {{ x: number, y: number }} point */
  _hitTest(point) {
    const list = this._scene.interactiveObjects();
    for (let i = list.length - 1; i >= 0; i -= 1) {
      const obj = list[i];
      if (obj.containsPoint?.(point)) return obj;
    }
    return null;
  }
}
