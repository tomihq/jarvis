import { HAND_EVENT_TYPES } from "./hand_input.js";

/**
 * Transforms HandEvent → SceneObject mutations (grab / move / release).
 * Does not touch the DOM; objects call render() themselves.
 *
 * MVP: pinch.start / pinch.end (+ hand.move in step 4).
 * hand.rotate is ignored until a later step.
 */
export class InteractionEngine {
  /**
   * @param {object} opts
   * @param {import('./hand_input.js').HandInput} opts.handInput
   * @param {import('./scene.js').Scene} opts.scene
   */
  constructor({ handInput, scene }) {
    if (!handInput || typeof handInput.onEvent !== "function") {
      throw new Error("InteractionEngine requires handInput with onEvent");
    }
    if (!scene) {
      throw new Error("InteractionEngine requires scene");
    }
    this._handInput = handInput;
    this._scene = scene;
    /** @type {{ handId: string, objectId: string } | null} */
    this.grabState = null;
    this._unsubscribe = handInput.onEvent((event) => this._onHandEvent(event));
  }

  /** Stop listening to hand events. */
  dispose() {
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
    this.grabState = null;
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
        // Post-MVP: intentionally no-op.
        break;
      default:
        break;
    }
  }

  /**
   * @param {import('./hand_input.js').PinchEvent} event
   */
  _onPinchStart(event) {
    if (this.grabState) {
      return;
    }
    const hit = this._hitTest(event.position);
    if (!hit) {
      return;
    }
    this.grabState = { handId: event.handId, objectId: hit.id };
    if (typeof hit.onGrab === "function") {
      hit.onGrab({ handId: event.handId, position: event.position });
    }
    hit.render();
  }

  /**
   * @param {import('./hand_input.js').PinchEvent} event
   */
  _onPinchEnd(event) {
    if (!this.grabState || this.grabState.handId !== event.handId) {
      return;
    }
    const obj = this._scene.get(this.grabState.objectId);
    this.grabState = null;
    if (obj && typeof obj.onRelease === "function") {
      obj.onRelease({ handId: event.handId, position: event.position });
    }
    obj?.render();
  }

  /**
   * @param {import('./hand_input.js').HandMoveEvent} event
   */
  _onMove(event) {
    if (!this.grabState || this.grabState.handId !== event.handId) {
      return;
    }
    const obj = this._scene.get(this.grabState.objectId);
    if (!obj) {
      this.grabState = null;
      return;
    }
    const dx = event.delta?.x ?? 0;
    const dy = event.delta?.y ?? 0;
    obj.position = {
      x: obj.position.x + dx,
      y: obj.position.y + dy,
    };
    if (typeof obj.onMove === "function") {
      obj.onMove({
        handId: event.handId,
        position: event.position,
        delta: event.delta,
      });
    }
    obj.render();
  }

  /**
   * @param {{ x: number, y: number }} point
   * @returns {import('./scene_object.js').SceneObject | null}
   */
  _hitTest(point) {
    const candidates = this._scene.interactiveObjects();
    // Last spawned / later in list wins if overlapping (simple MVP).
    for (let i = candidates.length - 1; i >= 0; i -= 1) {
      const obj = candidates[i];
      if (typeof obj.containsPoint === "function" && obj.containsPoint(point)) {
        return obj;
      }
    }
    return null;
  }
}
