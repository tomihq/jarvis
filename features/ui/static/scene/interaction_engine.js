import { HAND_EVENT_TYPES } from "./hand_input.js";
import { clampPosition } from "./layout.js";

/** Keep widgets away from screen corners (hand tracking dies there). */
export const VIEWPORT_INSET = 48;

/**
 * Thin HandEvent interpreter → SceneObject geometry.
 *
 * Protocol (hand_gesture / hand_canvas):
 *   pinch.start  → if no owner: hit-test (highest zIndex) → grab + bringToFront
 *                  latch cursor−object offset
 *   hand.move    → if owner (and not resizing): position = cursor − offset
 *   resize.start → if owner grabbed AND helper is on the object:
 *                  latch nearest corner + offset (UI spatial rule)
 *   resize.move  → resizeFromCorner(corner, helper - offset)
 *   resize.end / pinch.end(owner|helper) → end resize;
 *                  pinch.end(owner) also releases grab
 *   onRelease / onScale (optional) fire when geometry settles
 *
 * Palm cursors: visible while a hand is free. Hidden per-hand when that
 * hand is busy (owner grab, or helper resize). The other hand stays visible.
 */
export class InteractionEngine {
  /**
   * @param {object} opts
   * @param {import('./hand_input.js').HandInput} opts.handInput
   * @param {import('./scene.js').Scene} opts.scene
   * @param {import('./hand_pointer.js').HandPointers | null} [opts.pointers]
   * @param {import('./hand_pointer.js').HandPointers | null} [opts.pointer] deprecated alias
   */
  constructor({ handInput, scene, pointers = null, pointer = null }) {
    if (!handInput || typeof handInput.onEvent !== "function") {
      throw new Error("InteractionEngine requires handInput with onEvent");
    }
    if (!scene) {
      throw new Error("InteractionEngine requires scene");
    }
    this._scene = scene;
    this._pointers = pointers || pointer;
    /** @type {{ handId: string, objectId: string, offset: { x: number, y: number }, cursor: { x: number, y: number } } | null} */
    this.grabState = null;
    /** @type {{ ownerHandId: string, helperHandId: string, objectId: string, corner: string, offset: { x: number, y: number } } | null} */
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
    this._pointers?.hide?.();
    this._pointers?.destroy?.();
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
    this._cursor(event.handId, event.position);
    if (this.grabState) return;

    const hit = this._hitTest(event.position);
    if (!hit) return;

    // Topmost under the pinch wins; raise it so paint matches grab.
    this._scene.bringToFront?.(hit.id);

    this.grabState = {
      handId: event.handId,
      objectId: hit.id,
      cursor: { x: event.position.x, y: event.position.y },
      // Keep the grab point under the cursor (absolute follow).
      offset: {
        x: event.position.x - hit.position.x,
        y: event.position.y - hit.position.y,
      },
    };
    hit.grabbed = true;
    hit.activeCorner = null;
    hit.render();
    this._cursor(event.handId, event.position);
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
      if (resizedObj) {
        resizedObj.activeCorner = null;
        resizedObj.render();
      }
      // Helper pinch-end ends resize without releasing the owner grab.
      if (resizedObj && (!this.grabState || this.grabState.handId !== event.handId)) {
        this._notify(resizedObj, "onScale");
        this._relatchGrabOffset();
      }
    }

    this._cursor(event.handId, event.position);

    if (!this.grabState || this.grabState.handId !== event.handId) return;

    const obj = this._scene.get(this.grabState.objectId);
    this.grabState = null;
    this.resizeState = null;
    if (obj) {
      obj.grabbed = false;
      obj.activeCorner = null;
      obj.render();
      this._notify(obj, "onRelease");
    }
    this._cursor(event.handId, event.position);
  }

  /** @param {import('./hand_input.js').HandMoveEvent} event */
  _move(event) {
    this._cursor(event.handId, event.position);

    if (!this.grabState || this.grabState.handId !== event.handId) return;

    this.grabState.cursor = { x: event.position.x, y: event.position.y };

    // Owner anchors the figure while helper resizes — don't fight corner drag.
    if (this.resizeState) return;

    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) {
      this.grabState = null;
      this.resizeState = null;
      return;
    }
    const { offset } = this.grabState;
    obj.position = {
      x: event.position.x - offset.x,
      y: event.position.y - offset.y,
    };
    this._clampObject(obj);
    obj.render();
  }

  /**
   * After geometry changes under an active grab, rebuild offset from the
   * last known owner cursor so the next move does not jump the box.
   */
  _relatchGrabOffset() {
    if (!this.grabState) return;
    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) return;
    const { cursor } = this.grabState;
    this.grabState.offset = {
      x: cursor.x - obj.position.x,
      y: cursor.y - obj.position.y,
    };
  }

  /** @param {import('./hand_input.js').ResizeStartEvent} event */
  _resizeStart(event) {
    if (!this.grabState || this.grabState.handId !== event.ownerHandId) return;
    if (this.resizeState) return;

    const obj = this._scene.get(this.grabState.objectId);
    if (!obj || typeof obj.nearestCorner !== "function") return;

    // Hitbox = the painted box. No corner halo outside the figure.
    if (!obj.containsPoint?.(event.position)) {
      this._cursor(event.helperHandId, event.position);
      return;
    }

    const corner = obj.nearestCorner(event.position);
    const cornerPt =
      typeof obj.cornerPoint === "function"
        ? obj.cornerPoint(corner)
        : event.position;
    const dx = event.position.x - cornerPt.x;
    const dy = event.position.y - cornerPt.y;

    this.resizeState = {
      ownerHandId: event.ownerHandId,
      helperHandId: event.helperHandId,
      objectId: obj.id,
      corner,
      offset: { x: dx, y: dy },
    };
    obj.activeCorner = corner;
    obj.render();
    this._cursor(event.helperHandId, event.position);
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
    const { corner, offset } = this.resizeState;
    obj.resizeFromCorner(corner, {
      x: event.position.x - offset.x,
      y: event.position.y - offset.y,
    });
    this._clampObject(obj);
    obj.render();
    this._cursor(event.helperHandId, event.position);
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
    if (obj) {
      obj.activeCorner = null;
      obj.render();
      this._notify(obj, "onScale");
      this._relatchGrabOffset();
    }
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

  /**
   * @param {string} handId
   * @param {{ x: number, y: number }} point
   */
  _cursor(handId, point) {
    const hit = this._hitTest(point);
    const isOwner = this.grabState?.handId === handId;
    const isHelper = this.resizeState?.helperHandId === handId;

    // Owner already owns the figure — don't let its motion clear hover.
    // Free hand (and helper before latch) still aim for hover feedback.
    if (!isOwner) {
      this._setHover(hit?.id ?? null);
    }

    if (!this._pointers) return;

    // Busy hands: chrome is the affordance. Free hand keeps its cursor.
    if (isOwner || isHelper) {
      this._pointers.hide?.(handId);
      return;
    }

    this._pointers.setPosition?.(handId, point, {
      hovering: Boolean(hit),
    });
  }

  /** @param {import('./scene_object.js').SceneObject} obj */
  _clampObject(obj) {
    const vp = this._viewport();
    if (!vp || !obj) return;
    const bounds =
      typeof obj.getBounds === "function"
        ? obj.getBounds()
        : { width: obj.width, height: obj.height };
    obj.position = clampPosition(
      obj.position,
      { width: bounds.width, height: bounds.height },
      vp,
      { margin: VIEWPORT_INSET }
    );
  }

  /** @returns {{ width: number, height: number } | null} */
  _viewport() {
    const root = this._scene?._root;
    if (!root) return null;
    const width = root.clientWidth || root.offsetWidth || 0;
    const height = root.clientHeight || root.offsetHeight || 0;
    if (!(width > 0) || !(height > 0)) return null;
    return { width, height };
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
    // Highest zIndex first so overlapping figures pick the one on top.
    const list = this._scene
      .interactiveObjects()
      .slice()
      .sort((a, b) => (Number(b.zIndex) || 0) - (Number(a.zIndex) || 0));
    for (const obj of list) {
      if (obj.containsPoint?.(point)) return obj;
    }
    return null;
  }
}
