import { HAND_EVENT_TYPES } from "./hand_input.js";

/**
 * Transforms HandEvent → SceneObject geometry mutations
 * (grab / move / scale / release). Content type is irrelevant — every
 * interactive figure is the same mutable box.
 *
 * Move only while pinching (hand_gesture pinch = closed hand).
 * Scale via hand.rotate while grabbed.
 *
 * Pinch position (thumb–index) can differ from palm (hand.move / hover).
 * We remember pinching state + last palm so grab still works when:
 * - fist closes slightly off the figure while palm is on it, or
 * - fist closes first, then palm enters the figure.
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
    this._handInput = handInput;
    this._scene = scene;
    this._pointer = pointer;
    /** @type {{ handId: string, objectId: string, offset: { x: number, y: number } } | null} */
    this.grabState = null;
    /** @type {string | null} */
    this.hoverObjectId = null;
    /** @type {Set<string>} */
    this._pinching = new Set();
    /** @type {Map<string, { x: number, y: number }>} */
    this._lastPalm = new Map();
    this._unsubscribe = handInput.onEvent((event) => this._onHandEvent(event));
  }

  /** Stop listening to hand events. */
  dispose() {
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
    this._clearHover();
    this.grabState = null;
    this._pinching.clear();
    this._lastPalm.clear();
    this._pointer?.hide?.();
  }

  /**
   * @param {import('./hand_input.js').HandEvent} event
   */
  _onHandEvent(event) {
    switch (event.type) {
      case HAND_EVENT_TYPES.PINCH_START:
        this._onPinchStart(event);
        break;
      case HAND_EVENT_TYPES.PINCH_END:
        this._onPinchEnd(event);
        break;
      case HAND_EVENT_TYPES.MOVE:
        this._onMove(event);
        break;
      case HAND_EVENT_TYPES.ROTATE:
        this._onRotate(event);
        break;
      default:
        break;
    }
  }

  /**
   * Scale the grabbed figure about its center (hand.rotate → scaleBy).
   * @param {import('./hand_input.js').HandRotateEvent} event
   */
  _onRotate(event) {
    if (!this.grabState || this.grabState.handId !== event.handId) {
      return;
    }
    const obj = this._scene.get(this.grabState.objectId);
    if (!obj || typeof obj.scaleBy !== "function") {
      return;
    }
    const delta = event.deltaRotation;
    if (typeof delta !== "number" || !Number.isFinite(delta) || delta === 0) {
      return;
    }
    // Small angular deltas → gentle size change; exp keeps factor > 0.
    const factor = Math.exp(delta * 0.35);
    obj.scaleBy(factor);
    const palm = this._lastPalm.get(event.handId);
    if (palm) {
      this.grabState.offset = {
        x: palm.x - obj.position.x,
        y: palm.y - obj.position.y,
      };
    }
    if (typeof obj.onScale === "function") {
      obj.onScale({ handId: event.handId, factor, deltaRotation: delta });
    }
    obj.render();
  }

  /**
   * @param {import('./hand_input.js').PinchEvent} event
   */
  _onPinchStart(event) {
    this._pinching.add(event.handId);
    const palm = this._lastPalm.get(event.handId);
    // Prefer palm (matches orange hover cursor); fall back to pinch tip.
    const hoverPoint = palm || event.position;
    this._updateHover(hoverPoint);
    this._syncPointer(hoverPoint);

    if (this.grabState) {
      return;
    }

    const hit =
      this._hitTest(hoverPoint) ||
      (palm ? this._hitTest(event.position) : null) ||
      this._hitTest(event.position);
    if (!hit) {
      return;
    }

    this._beginGrab(event.handId, hit, hoverPoint);
  }

  /**
   * @param {import('./hand_input.js').PinchEvent} event
   */
  _onPinchEnd(event) {
    this._pinching.delete(event.handId);
    if (!this.grabState || this.grabState.handId !== event.handId) {
      this._updateHover(event.position);
      this._syncPointer(event.position);
      return;
    }
    const obj = this._scene.get(this.grabState.objectId);
    this.grabState = null;
    if (obj) {
      obj.grabbed = false;
      if (typeof obj.onRelease === "function") {
        obj.onRelease({ handId: event.handId, position: event.position });
      }
      obj.render();
    }
    this._updateHover(event.position);
    this._syncPointer(event.position);
  }

  /**
   * @param {import('./hand_input.js').HandMoveEvent} event
   */
  _onMove(event) {
    this._lastPalm.set(event.handId, {
      x: event.position.x,
      y: event.position.y,
    });

    if (this.grabState && this.grabState.handId === event.handId) {
      this._followGrabbed(event);
      this._updateHover(event.position);
      this._syncPointer(event.position);
      return;
    }

    this._updateHover(event.position);

    // Fist already closed, palm entered the cube afterward.
    if (this._pinching.has(event.handId) && !this.grabState) {
      const hit = this._hitTest(event.position);
      if (hit) {
        this._beginGrab(event.handId, hit, event.position);
        this._syncPointer(event.position);
        return;
      }
    }

    this._syncPointer(event.position);
  }

  /**
   * @param {string} handId
   * @param {import('./scene_object.js').SceneObject} hit
   * @param {{ x: number, y: number }} position
   */
  _beginGrab(handId, hit, position) {
    this.grabState = {
      handId,
      objectId: hit.id,
      offset: {
        x: position.x - hit.position.x,
        y: position.y - hit.position.y,
      },
    };
    hit.grabbed = true;
    if (typeof hit.onGrab === "function") {
      hit.onGrab({ handId, position });
    }
    hit.render();
    this._syncPointer(position);
  }

  /**
   * @param {import('./hand_input.js').HandMoveEvent} event
   */
  _followGrabbed(event) {
    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) {
      this.grabState = null;
      return;
    }
    const { offset } = this.grabState;
    const next = {
      x: event.position.x - offset.x,
      y: event.position.y - offset.y,
    };
    const delta = {
      x: next.x - obj.position.x,
      y: next.y - obj.position.y,
    };
    obj.position = next;
    if (typeof obj.onMove === "function") {
      obj.onMove({
        handId: event.handId,
        position: event.position,
        delta: event.delta || delta,
      });
    }
    obj.render();
  }

  /**
   * @param {{ x: number, y: number }} point
   */
  _updateHover(point) {
    const hit = this._hitTest(point);
    const nextId = hit ? hit.id : null;
    if (nextId === this.hoverObjectId) {
      return;
    }
    if (this.hoverObjectId) {
      const prev = this._scene.get(this.hoverObjectId);
      if (prev) {
        prev.hovered = false;
        prev.render();
      }
    }
    this.hoverObjectId = nextId;
    if (hit) {
      hit.hovered = true;
      hit.render();
    }
  }

  _clearHover() {
    if (!this.hoverObjectId) return;
    const prev = this._scene.get(this.hoverObjectId);
    if (prev) {
      prev.hovered = false;
      prev.render();
    }
    this.hoverObjectId = null;
  }

  /**
   * @param {{ x: number, y: number }} point
   */
  _syncPointer(point) {
    if (!this._pointer) return;
    this._pointer.setPosition(point, {
      hovering: Boolean(this.hoverObjectId),
      grabbing: Boolean(this.grabState),
    });
  }

  /**
   * Strict bounds — cursor must be inside the visible rectangle.
   * @param {{ x: number, y: number }} point
   * @returns {import('./scene_object.js').SceneObject | null}
   */
  _hitTest(point) {
    const candidates = this._scene.interactiveObjects();
    for (let i = candidates.length - 1; i >= 0; i -= 1) {
      const obj = candidates[i];
      if (typeof obj.containsPoint === "function" && obj.containsPoint(point)) {
        return obj;
      }
    }
    return null;
  }
}
