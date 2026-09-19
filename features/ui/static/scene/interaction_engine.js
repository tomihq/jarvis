import { HAND_EVENT_TYPES } from "./hand_input.js";
import { clampPosition } from "./layout.js";
import { normalizeHandId } from "./hand_pointer.js";

/** Keep widgets away from screen corners (hand tracking dies there). */
export const VIEWPORT_INSET = 48;

/**
 * @typedef {{ handId: string, objectId: string, offset: { x: number, y: number }, cursor: { x: number, y: number } }} GrabState
 * @typedef {{ ownerHandId: string, helperHandId: string, objectId: string, corner: string, offset: { x: number, y: number } }} ResizeState
 */

/**
 * Thin HandEvent interpreter → SceneObject geometry.
 *
 * Hands are independent processes on the canvas:
 *   pinch.start  → hit-test (highest zIndex)
 *                  • free object → this hand grabs + bringToFront
 *                  • already owned by the other hand → this hand helps resize
 *                  • never two grabs on the same object
 *   hand.move    → if this hand owns an object (and that object is not
 *                  mid-resize): position = cursor − offset
 *                  if this hand is resize helper: same as resize.move
 *   resize.start / resize.move / resize.end → wire protocol (gesture client);
 *                  same ownership rules as pinch-driven helper resize
 *   pinch.end(helper) → end resize; owner keeps grab
 *   pinch.end(owner)  → end resize + release that hand's grab only
 *   onRelease / onScale (optional) fire when geometry settles
 *
 * Palm cursors: visible while a hand is free. Hidden per-hand when that
 * hand is busy (owner grab, or helper resize). The other hand stays visible.
 *
 * Hover is per-hand: each free hand can highlight a different figure.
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
    /** @type {Map<string, GrabState>} handKey → grab */
    this._grabs = new Map();
    /** @type {ResizeState | null} */
    this.resizeState = null;
    /** @type {Map<string, string>} handKey (Left|Right) → objectId */
    this._hoverByHand = new Map();
    this._unsubscribe = handInput.onEvent((e) => this._onHandEvent(e));
  }

  /** Object ids currently under at least one free hand. */
  get hoverObjectIds() {
    return [...new Set(this._hoverByHand.values())];
  }

  /**
   * Sole active grab when exactly one hand is grabbing; else null.
   * Prefer {@link getGrab} when both hands may hold objects.
   * @returns {GrabState | null}
   */
  get grabState() {
    if (this._grabs.size !== 1) return null;
    return [...this._grabs.values()][0];
  }

  /**
   * @param {string} handId
   * @returns {GrabState | null}
   */
  getGrab(handId) {
    return this._getGrab(handId);
  }

  dispose() {
    this._unsubscribe?.();
    this._unsubscribe = null;
    this._clearAllHovers();
    this.resizeState = null;
    this._grabs.clear();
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

    // This hand already busy (grabbing or helping resize).
    if (this._getGrab(event.handId)) return;
    if (this.resizeState?.helperHandId === event.handId) return;

    const hit = this._hitTest(event.position);
    if (!hit) return;

    const owner = this._grabForObject(hit.id);
    if (owner) {
      // Same object: other hand owns it → this hand only helps resize.
      if (this._handKey(owner.handId) === this._handKey(event.handId)) return;
      this._beginResize({
        ownerHandId: owner.handId,
        helperHandId: event.handId,
        objectId: hit.id,
        position: event.position,
      });
      return;
    }

    // Free object → this hand grabs (other hand may hold a different object).
    this._scene.bringToFront?.(hit.id);
    this._setGrab(event.handId, {
      handId: event.handId,
      objectId: hit.id,
      cursor: { x: event.position.x, y: event.position.y },
      offset: {
        x: event.position.x - hit.position.x,
        y: event.position.y - hit.position.y,
      },
    });
    hit.grabbed = true;
    hit.activeCorner = null;
    hit.render();
    this._cursor(event.handId, event.position);
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchEnd(event) {
    const isHelper =
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(event.handId);
    const isResizeOwner =
      this.resizeState &&
      this._handKey(this.resizeState.ownerHandId) === this._handKey(event.handId);
    const wasResizing = Boolean(isHelper || isResizeOwner);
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
      if (resizedObj && isHelper) {
        this._notify(resizedObj, "onScale");
        this._relatchGrabOffset(resizedObj.id);
      }
    }

    this._cursor(event.handId, event.position);

    const grab = this._getGrab(event.handId);
    if (!grab) return;

    const obj = this._scene.get(grab.objectId);
    this._deleteGrab(event.handId);
    // Owner release also drops any leftover resize on that figure.
    if (
      this.resizeState &&
      this._handKey(this.resizeState.ownerHandId) === this._handKey(event.handId)
    ) {
      this.resizeState = null;
      if (obj) {
        obj.activeCorner = null;
      }
    }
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

    // Helper mid-resize: drive corner from hand.move (independent pinches).
    if (
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(event.handId)
    ) {
      this._applyResizeAt(event.position, event.handId);
      return;
    }

    const grab = this._getGrab(event.handId);
    if (!grab) return;

    grab.cursor = { x: event.position.x, y: event.position.y };

    // Owner anchors the figure while helper resizes — don't fight corner drag.
    if (
      this.resizeState &&
      this.resizeState.objectId === grab.objectId
    ) {
      return;
    }

    const obj = this._scene.get(grab.objectId);
    if (!obj) {
      this._deleteGrab(event.handId);
      return;
    }
    const { offset } = grab;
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
   * @param {string} [objectId]
   */
  _relatchGrabOffset(objectId) {
    const grab = objectId
      ? this._grabForObject(objectId)
      : this.grabState;
    if (!grab) return;
    const obj = this._scene.get(grab.objectId);
    if (!obj) return;
    const { cursor } = grab;
    grab.offset = {
      x: cursor.x - obj.position.x,
      y: cursor.y - obj.position.y,
    };
  }

  /**
   * Shared latch for pinch-driven helper and wire resize.start.
   * @param {{ ownerHandId: string, helperHandId: string, objectId: string, position: { x: number, y: number } }} args
   */
  _beginResize({ ownerHandId, helperHandId, objectId, position }) {
    if (this.resizeState) return false;
    const owner = this._getGrab(ownerHandId);
    if (!owner || owner.objectId !== objectId) return false;

    const obj = this._scene.get(objectId);
    if (!obj || typeof obj.nearestCorner !== "function") return false;
    if (!obj.containsPoint?.(position)) {
      this._cursor(helperHandId, position);
      return false;
    }

    const corner = obj.nearestCorner(position);
    const cornerPt =
      typeof obj.cornerPoint === "function"
        ? obj.cornerPoint(corner)
        : position;
    this.resizeState = {
      ownerHandId,
      helperHandId,
      objectId: obj.id,
      corner,
      offset: {
        x: position.x - cornerPt.x,
        y: position.y - cornerPt.y,
      },
    };
    obj.activeCorner = corner;
    obj.render();
    this._cursor(helperHandId, position);
    return true;
  }

  /** @param {import('./hand_input.js').ResizeStartEvent} event */
  _resizeStart(event) {
    const owner = this._getGrab(event.ownerHandId);
    if (!owner) return;
    this._beginResize({
      ownerHandId: event.ownerHandId,
      helperHandId: event.helperHandId,
      objectId: owner.objectId,
      position: event.position,
    });
  }

  /** @param {import('./hand_input.js').ResizeMoveEvent} event */
  _resizeMove(event) {
    if (!this.resizeState) return;
    if (
      this._handKey(this.resizeState.ownerHandId) !==
        this._handKey(event.ownerHandId) ||
      this._handKey(this.resizeState.helperHandId) !==
        this._handKey(event.helperHandId)
    ) {
      return;
    }
    this._applyResizeAt(event.position, event.helperHandId);
  }

  /**
   * @param {{ x: number, y: number }} position
   * @param {string} helperHandId
   */
  _applyResizeAt(position, helperHandId) {
    if (!this.resizeState) return;
    const obj = this._scene.get(this.resizeState.objectId);
    if (!obj) {
      this.resizeState = null;
      return;
    }
    const { corner, offset } = this.resizeState;
    obj.resizeFromCorner(corner, {
      x: position.x - offset.x,
      y: position.y - offset.y,
    });
    this._clampObject(obj);
    obj.render();
    this._cursor(helperHandId, position);
  }

  /** @param {import('./hand_input.js').ResizeEndEvent} event */
  _resizeEnd(event) {
    if (!this.resizeState) return;
    if (
      this._handKey(this.resizeState.ownerHandId) !==
        this._handKey(event.ownerHandId) ||
      this._handKey(this.resizeState.helperHandId) !==
        this._handKey(event.helperHandId)
    ) {
      return;
    }
    const obj = this._scene.get(this.resizeState.objectId);
    const objectId = this.resizeState.objectId;
    this.resizeState = null;
    if (obj) {
      obj.activeCorner = null;
      obj.render();
      this._notify(obj, "onScale");
      this._relatchGrabOffset(objectId);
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
    const isOwner = Boolean(this._getGrab(handId));
    const isHelper =
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(handId);

    // Busy hands: grab/resize chrome is the affordance — drop that hand's hover.
    // Free hands each keep their own highlight (two widgets can light up).
    if (isOwner || isHelper) {
      this._setHandHover(handId, null);
    } else {
      this._setHandHover(handId, hit?.id ?? null);
    }

    if (!this._pointers) return;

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

  /**
   * @param {string} handId
   * @param {string | null} objectId
   */
  _setHandHover(handId, objectId) {
    const key = this._handKey(handId);
    if (!key) return;
    const prev = this._hoverByHand.get(key) ?? null;
    const next = objectId || null;
    if (prev === next) return;
    if (next) this._hoverByHand.set(key, next);
    else this._hoverByHand.delete(key);
    this._syncHoverFlags();
  }

  _clearAllHovers() {
    if (this._hoverByHand.size === 0) return;
    this._hoverByHand.clear();
    this._syncHoverFlags();
  }

  /** Apply union of per-hand hits → each figure's `hovered` flag. */
  _syncHoverFlags() {
    const wanted = new Set(this._hoverByHand.values());
    for (const obj of this._scene.all()) {
      const next = wanted.has(obj.id);
      if (Boolean(obj.hovered) === next) continue;
      obj.hovered = next;
      obj.render();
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

  /** @param {string} handId */
  _handKey(handId) {
    return normalizeHandId(handId) || String(handId || "");
  }

  /**
   * @param {string} handId
   * @returns {GrabState | null}
   */
  _getGrab(handId) {
    const key = this._handKey(handId);
    if (!key) return null;
    return this._grabs.get(key) ?? null;
  }

  /**
   * @param {string} handId
   * @param {GrabState} state
   */
  _setGrab(handId, state) {
    const key = this._handKey(handId);
    if (!key) return;
    this._grabs.set(key, state);
  }

  /** @param {string} handId */
  _deleteGrab(handId) {
    const key = this._handKey(handId);
    if (!key) return;
    this._grabs.delete(key);
  }

  /**
   * @param {string} objectId
   * @returns {GrabState | null}
   */
  _grabForObject(objectId) {
    for (const grab of this._grabs.values()) {
      if (grab.objectId === objectId) return grab;
    }
    return null;
  }
}
