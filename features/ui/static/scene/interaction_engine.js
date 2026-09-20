import { HAND_EVENT_TYPES } from "./hand_input.js";
import { clampPosition } from "./layout.js";
import { normalizeHandId } from "./hand_pointer.js";

/** Keep widgets away from screen corners (hand tracking dies there). */
export const VIEWPORT_INSET = 48;

/**
 * @typedef {{ handId: string, objectId: string, offset: { x: number, y: number }, cursor: { x: number, y: number } }} GrabState
 * @typedef {{ handId: string, objectId: string, cursor: { x: number, y: number } }} PinchState
 * @typedef {{ ownerHandId: string, helperHandId: string, objectId: string, corner: string, offset: { x: number, y: number } }} ResizeState
 */

/**
 * Thin HandEvent interpreter → SceneObject geometry.
 *
 * Protocol (hand_gesture wire — no resize.* on the wire):
 *   hand.move              → free palm: hover / palm cursor only
 *   grab.start|move|end    → fist: select + translate
 *   pinch.start|move|end   → thumb–index: solo stretch / helper
 *
 * Ownership + derived resize (consumer-side):
 *   1st hand pinch OR fist on an object → owner
 *   2nd hand pinch while owner still holds → resize.start
 *   helper pinch.move → resize.move (corner-follow from helper cursor)
 *   helper corner by hand: Left → tl (−x/−y), Right → br (+x/+y)
 *   helper pinch.end / owner release → resize.end
 *
 * Palm cursors: visible while a hand is free. Hidden per-hand when that
 * hand is busy (grab or pinch/resize). The other hand stays visible.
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
    /** @type {Map<string, PinchState>} handKey → pinch owner */
    this._pinches = new Map();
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

  /**
   * @param {string} handId
   * @returns {PinchState | null}
   */
  getPinch(handId) {
    return this._getPinch(handId);
  }

  dispose() {
    this._unsubscribe?.();
    this._unsubscribe = null;
    this._clearAllHovers();
    this.resizeState = null;
    this._grabs.clear();
    this._pinches.clear();
    this._pointers?.hide?.();
    this._pointers?.destroy?.();
  }

  /** @param {import('./hand_input.js').HandEvent} event */
  _onHandEvent(event) {
    switch (event.type) {
      case HAND_EVENT_TYPES.GRAB_START:
        this._grabStart(event);
        break;
      case HAND_EVENT_TYPES.GRAB_MOVE:
        this._grabMove(event);
        break;
      case HAND_EVENT_TYPES.GRAB_END:
        this._grabEnd(event);
        break;
      case HAND_EVENT_TYPES.PINCH_START:
        this._pinchStart(event);
        break;
      case HAND_EVENT_TYPES.PINCH_MOVE:
        this._pinchMove(event);
        break;
      case HAND_EVENT_TYPES.PINCH_END:
        this._pinchEnd(event);
        break;
      case HAND_EVENT_TYPES.MOVE:
        this._palmMove(event);
        break;
      default:
        break;
    }
  }

  /** Free palm — hover / cursor only. Never translates a grab. */
  /** @param {import('./hand_input.js').HandMoveEvent} event */
  _palmMove(event) {
    this._cursor(event.handId, event.position);
  }

  /** @param {import('./hand_input.js').GrabEvent} event */
  _grabStart(event) {
    this._cursor(event.handId, event.position);

    if (this._getGrab(event.handId) || this._getPinch(event.handId)) return;
    if (this.resizeState?.helperHandId === event.handId) return;

    const hit = this._hitTest(event.position);
    if (!hit) return;

    // Already owned (fist or pinch) — do not steal.
    if (this._ownerForObject(hit.id)) return;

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

  /** @param {import('./hand_input.js').GrabEvent} event */
  _grabMove(event) {
    this._cursor(event.handId, event.position);

    const grab = this._getGrab(event.handId);
    if (!grab) return;

    grab.cursor = { x: event.position.x, y: event.position.y };

    // Anchor while the other hand pinches a resize on this figure.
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

  /** @param {import('./hand_input.js').GrabEvent} event */
  _grabEnd(event) {
    this._cursor(event.handId, event.position);

    const isResizeOwner =
      this.resizeState &&
      this._handKey(this.resizeState.ownerHandId) === this._handKey(event.handId);
    const resizedObj = isResizeOwner
      ? this._scene.get(this.resizeState.objectId)
      : null;
    if (isResizeOwner) {
      this.resizeState = null;
      if (resizedObj) {
        resizedObj.activeCorner = null;
        resizedObj.render();
        this._notify(resizedObj, "onScale");
      }
    }

    const grab = this._getGrab(event.handId);
    if (!grab) return;

    const obj = this._scene.get(grab.objectId);
    this._deleteGrab(event.handId);
    if (obj) {
      obj.grabbed = false;
      obj.activeCorner = null;
      obj.render();
      this._notify(obj, "onRelease");
    }
    this._cursor(event.handId, event.position);
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchStart(event) {
    this._cursor(event.handId, event.position);

    if (this._getGrab(event.handId) || this._getPinch(event.handId)) return;
    if (this.resizeState?.helperHandId === event.handId) return;

    const hit = this._hitTest(event.position);
    if (!hit) return;

    // 2nd pinch while an owner (fist or pinch) still holds → derived resize.start
    const owner = this._ownerForObject(hit.id);
    if (owner) {
      if (this._handKey(owner.handId) === this._handKey(event.handId)) return;
      this._beginResize({
        ownerHandId: owner.handId,
        helperHandId: event.handId,
        objectId: hit.id,
        position: event.position,
      });
      return;
    }

    // First pinch on this object → owner (+ solo stretch on helper-side corner).
    // Left stretches toward −x/−y (tl); Right toward +x/+y (br).
    this._scene.bringToFront?.(hit.id);
    const pinch = {
      handId: event.handId,
      objectId: hit.id,
      cursor: { x: event.position.x, y: event.position.y },
    };
    const corner = this._cornerForHand(event.handId);
    if (corner && typeof hit.cornerPoint === "function") {
      const cornerPt = hit.cornerPoint(corner);
      pinch._soloCorner = corner;
      pinch._soloOffset = {
        x: event.position.x - cornerPt.x,
        y: event.position.y - cornerPt.y,
      };
      hit.activeCorner = corner;
      hit.render();
    }
    this._setPinch(event.handId, pinch);
    this._cursor(event.handId, event.position);
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchMove(event) {
    this._cursor(event.handId, event.position);

    if (
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(event.handId)
    ) {
      this._applyResizeAt(event.position, event.handId);
      return;
    }

    const pinch = this._getPinch(event.handId);
    if (!pinch) return;

    pinch.cursor = { x: event.position.x, y: event.position.y };

    // Solo pinch stretch while not in bimanual resize on this figure.
    if (
      pinch._soloCorner &&
      (!this.resizeState || this.resizeState.objectId !== pinch.objectId)
    ) {
      this._applySoloStretch(pinch, event.position);
    }
  }

  /**
   * Single-hand estirar: corner was latched on pinch.start.
   * @param {PinchState} pinch
   * @param {{ x: number, y: number }} position
   */
  _applySoloStretch(pinch, position) {
    const obj = this._scene.get(pinch.objectId);
    if (!obj || !pinch._soloCorner) return;
    const offset = pinch._soloOffset || { x: 0, y: 0 };
    obj.resizeFromCorner(pinch._soloCorner, {
      x: position.x - offset.x,
      y: position.y - offset.y,
    });
    this._clampObject(obj);
    obj.render();
  }

  /** @param {import('./hand_input.js').PinchEvent} event */
  _pinchEnd(event) {
    const isHelper =
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(event.handId);
    const isResizeOwner =
      this.resizeState &&
      this._handKey(this.resizeState.ownerHandId) === this._handKey(event.handId);
    const wasBimanual = Boolean(isHelper || isResizeOwner);
    const resizedObj = wasBimanual
      ? this._scene.get(this.resizeState.objectId)
      : null;

    if (wasBimanual) {
      this.resizeState = null;
      if (resizedObj) {
        resizedObj.activeCorner = null;
        resizedObj.render();
      }
      if (resizedObj && isHelper) {
        this._notify(resizedObj, "onScale");
        this._relatchGrabOffset(resizedObj.id);
      }
    }

    this._cursor(event.handId, event.position);

    const pinch = this._getPinch(event.handId);
    if (!pinch) {
      // Helper had no pinch ownership entry — just clear cursor busy state.
      return;
    }

    const obj = this._scene.get(pinch.objectId);
    const hadSolo = Boolean(pinch._soloCorner);
    this._deletePinch(event.handId);

    // Owner release also drops any leftover bimanual resize on that figure.
    if (
      this.resizeState &&
      this._handKey(this.resizeState.ownerHandId) === this._handKey(event.handId)
    ) {
      this.resizeState = null;
      if (obj) obj.activeCorner = null;
    }

    if (obj) {
      obj.activeCorner = null;
      obj.render();
      if (wasBimanual && isResizeOwner) {
        this._notify(obj, "onScale");
      } else if (hadSolo && !wasBimanual) {
        this._notify(obj, "onScale");
      }
    }
    this._cursor(event.handId, event.position);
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
   * Derived resize.start: latch helper pinch against an existing owner
   * (fist grab or pinch). Helper cursor drives corner-follow.
   * Corner is chosen by helper hand, not nearest point:
   *   Left  → tl (−x, −y)
   *   Right → br (+x, +y)
   * @param {{ ownerHandId: string, helperHandId: string, objectId: string, position: { x: number, y: number } }} args
   */
  _beginResize({ ownerHandId, helperHandId, objectId, position }) {
    if (this.resizeState) return false;

    const grabOwner = this._getGrab(ownerHandId);
    const pinchOwner = this._getPinch(ownerHandId);
    const owns =
      (grabOwner && grabOwner.objectId === objectId) ||
      (pinchOwner && pinchOwner.objectId === objectId);
    if (!owns) return false;

    // Solo stretch on pinch-owner ends when helper joins.
    if (pinchOwner?._soloCorner) {
      delete pinchOwner._soloCorner;
      delete pinchOwner._soloOffset;
    }

    const obj = this._scene.get(objectId);
    if (!obj) return false;
    if (!obj.containsPoint?.(position)) {
      this._cursor(helperHandId, position);
      return false;
    }

    const corner = this._cornerForHand(helperHandId);
    if (!corner) return false;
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

  /**
   * Resize axis by hand: Left → tl (−x/−y), Right → br (+x/+y).
   * @param {string} handId
   * @returns {"tl" | "br" | null}
   */
  _cornerForHand(handId) {
    const key = this._handKey(handId);
    if (key === "Left") return "tl";
    if (key === "Right") return "br";
    return null;
  }

  /**
   * Active owner for an object: fist grab or pinch (first hand wins).
   * @param {string} objectId
   * @returns {{ handId: string, kind: "grab" | "pinch" } | null}
   */
  _ownerForObject(objectId) {
    const grab = this._grabForObject(objectId);
    if (grab) return { handId: grab.handId, kind: "grab" };
    const pinch = this._pinchForObject(objectId);
    if (pinch) return { handId: pinch.handId, kind: "pinch" };
    return null;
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
    const isOwner = Boolean(this._getGrab(handId) || this._getPinch(handId));
    const isHelper =
      this.resizeState &&
      this._handKey(this.resizeState.helperHandId) === this._handKey(handId);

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

  /**
   * @param {string} handId
   * @returns {PinchState | null}
   */
  _getPinch(handId) {
    const key = this._handKey(handId);
    if (!key) return null;
    return this._pinches.get(key) ?? null;
  }

  /**
   * @param {string} handId
   * @param {PinchState} state
   */
  _setPinch(handId, state) {
    const key = this._handKey(handId);
    if (!key) return;
    this._pinches.set(key, state);
  }

  /** @param {string} handId */
  _deletePinch(handId) {
    const key = this._handKey(handId);
    if (!key) return;
    this._pinches.delete(key);
  }

  /**
   * @param {string} objectId
   * @returns {PinchState | null}
   */
  _pinchForObject(objectId) {
    for (const pinch of this._pinches.values()) {
      if (pinch.objectId === objectId) return pinch;
    }
    return null;
  }
}
