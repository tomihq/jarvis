import { HAND_EVENT_TYPES } from "./hand_input.js";

/**
 * Deterministic HandInput for tests and HUD demos (no camera).
 * Emits 2D HandEvents directly — no 3D projection.
 */
export class FakeHandInput {
  constructor() {
    /** @type {Set<(event: import('./hand_input.js').HandEvent) => void>} */
    this._listeners = new Set();
  }

  /**
   * @param {(event: import('./hand_input.js').HandEvent) => void} callback
   * @returns {() => void}
   */
  onEvent(callback) {
    if (typeof callback !== "function") {
      throw new Error("onEvent requires a callback function");
    }
    this._listeners.add(callback);
    return () => {
      this._listeners.delete(callback);
    };
  }

  /**
   * @param {import('./hand_input.js').HandEvent} event
   */
  emit(event) {
    assertValidEvent(event);
    for (const cb of [...this._listeners]) {
      cb(event);
    }
  }

  /**
   * Emit a sequence of events in order.
   * @param {import('./hand_input.js').HandEvent[]} script
   */
  play(script) {
    if (!Array.isArray(script)) {
      throw new Error("play requires an array of HandEvents");
    }
    for (const event of script) {
      this.emit(event);
    }
  }
}

/**
 * @param {import('./hand_input.js').HandEvent} event
 */
function assertValidEvent(event) {
  if (!event || typeof event !== "object") {
    throw new Error("HandEvent must be an object");
  }
  if (!event.handId || typeof event.handId !== "string") {
    throw new Error("HandEvent.handId is required");
  }
  const { type } = event;
  if (
    type === HAND_EVENT_TYPES.PINCH_START ||
    type === HAND_EVENT_TYPES.PINCH_END
  ) {
    assertVec2(event.position, "position");
    return;
  }
  if (type === HAND_EVENT_TYPES.MOVE) {
    assertVec2(event.position, "position");
    assertVec2(event.delta, "delta");
    return;
  }
  if (type === HAND_EVENT_TYPES.ROTATE) {
    if (typeof event.deltaRotation !== "number") {
      throw new Error("hand.rotate requires numeric deltaRotation");
    }
    return;
  }
  throw new Error(`Unknown HandEvent type: ${type}`);
}

function assertVec2(v, name) {
  if (!v || typeof v.x !== "number" || typeof v.y !== "number") {
    throw new Error(`HandEvent.${name} must be { x, y }`);
  }
}
