import { HAND_EVENT_TYPES } from "../scene/hand_input.js";

const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = 8766;
const DEFAULT_RECONNECT_DELAY_MS = 500;
const DEFAULT_MAX_RECONNECT_DELAY_MS = 5000;

/**
 * hand_gesture wire protocol uses snake_case + normalized coords
 * (y origin at bottom). UI HandEvent uses camelCase + scene pixels
 * (y origin at top).
 *
 * Parse and validate a raw payload. Returns a UI HandEvent or null.
 * If `viewport` is provided, normalized positions/deltas are projected
 * to pixels; if omitted, values are passed through as-is (tests / pixels).
 *
 * @param {unknown} data
 * @param {{ width: number, height: number } | null} [viewport]
 * @returns {import('../scene/hand_input.js').HandEvent | null}
 */
export function parseHandEvent(data, viewport = null) {
  let obj = data;
  if (typeof data === "string") {
    try {
      obj = JSON.parse(data);
    } catch {
      return null;
    }
  }
  if (!obj || typeof obj !== "object") {
    return null;
  }

  const { type } = obj;

  if (
    type === HAND_EVENT_TYPES.RESIZE_START ||
    type === HAND_EVENT_TYPES.RESIZE_MOVE ||
    type === HAND_EVENT_TYPES.RESIZE_END
  ) {
    return parseResizeEvent(obj, viewport);
  }

  const handId = obj.handId ?? obj.hand_id;
  if (!handId || typeof handId !== "string") {
    return null;
  }

  if (
    type === HAND_EVENT_TYPES.PINCH_START ||
    type === HAND_EVENT_TYPES.PINCH_END
  ) {
    if (!isVec2(obj.position)) return null;
    return {
      type,
      handId,
      position: projectPoint(obj.position, viewport),
    };
  }
  if (type === HAND_EVENT_TYPES.MOVE) {
    const delta = obj.delta ?? obj.delta_position;
    if (!isVec2(obj.position) || !isVec2(delta)) return null;
    return {
      type,
      handId,
      position: projectPoint(obj.position, viewport),
      delta: projectDelta(delta, viewport),
    };
  }
  if (type === HAND_EVENT_TYPES.ROTATE) {
    const deltaRotation = obj.deltaRotation ?? obj.delta_rotation;
    if (typeof deltaRotation !== "number") return null;
    return {
      type,
      handId,
      deltaRotation,
    };
  }
  return null;
}

/**
 * @param {object} obj
 * @param {{ width: number, height: number } | null} viewport
 */
function parseResizeEvent(obj, viewport) {
  const ownerHandId = obj.ownerHandId ?? obj.owner_hand_id;
  const helperHandId = obj.helperHandId ?? obj.helper_hand_id;
  if (
    !ownerHandId ||
    typeof ownerHandId !== "string" ||
    !helperHandId ||
    typeof helperHandId !== "string"
  ) {
    return null;
  }

  if (obj.type === HAND_EVENT_TYPES.RESIZE_END) {
    return {
      type: HAND_EVENT_TYPES.RESIZE_END,
      ownerHandId,
      helperHandId,
    };
  }

  if (!isVec2(obj.position)) return null;

  if (obj.type === HAND_EVENT_TYPES.RESIZE_START) {
    return {
      type: HAND_EVENT_TYPES.RESIZE_START,
      ownerHandId,
      helperHandId,
      position: projectPoint(obj.position, viewport),
    };
  }

  if (obj.type === HAND_EVENT_TYPES.RESIZE_MOVE) {
    const delta = obj.delta ?? obj.delta_position;
    if (!isVec2(delta)) return null;
    return {
      type: HAND_EVENT_TYPES.RESIZE_MOVE,
      ownerHandId,
      helperHandId,
      position: projectPoint(obj.position, viewport),
      delta: projectDelta(delta, viewport),
    };
  }

  return null;
}

function isVec2(v) {
  return v && typeof v.x === "number" && typeof v.y === "number";
}

/**
 * Normalized (bottom-left origin) → scene pixels (top-left origin).
 * @param {{ x: number, y: number }} p
 * @param {{ width: number, height: number } | null} viewport
 */
function projectPoint(p, viewport) {
  if (!viewport || !(viewport.width > 0) || !(viewport.height > 0)) {
    return { x: p.x, y: p.y };
  }
  return {
    x: p.x * viewport.width,
    y: (1 - p.y) * viewport.height,
  };
}

/**
 * @param {{ x: number, y: number }} d
 * @param {{ width: number, height: number } | null} viewport
 */
function projectDelta(d, viewport) {
  if (!viewport || !(viewport.width > 0) || !(viewport.height > 0)) {
    return { x: d.x, y: d.y };
  }
  return {
    x: d.x * viewport.width,
    y: -d.y * viewport.height,
  };
}

/**
 * WebSocket consumer for hand_gesture → HandInput.emit.
 * No Scene / InteractionEngine knowledge.
 */
export class HandGestureClient {
  /**
   * @param {object} opts
   * @param {{ emit: (event: import('../scene/hand_input.js').HandEvent) => void }} opts.handInput
   * @param {string} [opts.host]
   * @param {number} [opts.port]
   * @param {typeof WebSocket} [opts.WebSocketImpl]
   * @param {number} [opts.reconnectDelayMs]
   * @param {number} [opts.maxReconnectDelayMs]
   * @param {() => ({ width: number, height: number } | null)} [opts.getViewport]
   */
  constructor({
    handInput,
    host = DEFAULT_HOST,
    port = DEFAULT_PORT,
    WebSocketImpl,
    reconnectDelayMs = DEFAULT_RECONNECT_DELAY_MS,
    maxReconnectDelayMs = DEFAULT_MAX_RECONNECT_DELAY_MS,
    getViewport = null,
  }) {
    if (!handInput || typeof handInput.emit !== "function") {
      throw new Error("HandGestureClient requires handInput with emit()");
    }
    this._handInput = handInput;
    this._host = host;
    this._port = port;
    this._WebSocketImpl =
      WebSocketImpl ||
      (typeof globalThis.WebSocket !== "undefined"
        ? globalThis.WebSocket
        : null);
    this._reconnectDelayMs = reconnectDelayMs;
    this._maxReconnectDelayMs = maxReconnectDelayMs;
    this._getViewport = typeof getViewport === "function" ? getViewport : null;

    /** @type {WebSocket | null} */
    this._ws = null;
    this._desiredConnected = false;
    this._reconnectTimer = null;
    this._currentDelay = reconnectDelayMs;
    this._connected = false;
    this._lastEventType = null;
    this._receivedCount = 0;
    this._rejectedCount = 0;
  }

  get url() {
    return `ws://${this._host}:${this._port}`;
  }

  /** @returns {boolean} */
  get connected() {
    return this._connected;
  }

  connect() {
    this._desiredConnected = true;
    this._openSocket();
  }

  disconnect() {
    this._desiredConnected = false;
    this._clearReconnectTimer();
    this._currentDelay = this._reconnectDelayMs;
    this._connected = false;
    this._closeSocket();
  }

  _openSocket() {
    if (!this._desiredConnected) return;

    if (this._ws) {
      const state = this._ws.readyState;
      // 0 CONNECTING, 1 OPEN
      if (state === 0 || state === 1) {
        return;
      }
      this._detachSocket(this._ws);
      this._ws = null;
    }

    if (!this._WebSocketImpl) {
      console.warn("[hand_gesture] WebSocket not available");
      return;
    }

    let ws;
    try {
      ws = new this._WebSocketImpl(this.url);
    } catch (err) {
      console.warn("[hand_gesture] connect failed:", err?.message || err);
      this._scheduleReconnect();
      return;
    }

    this._ws = ws;
    ws.onopen = () => {
      this._connected = true;
      this._currentDelay = this._reconnectDelayMs;
      console.info("[hand_gesture] connected", this.url);
    };
    ws.onmessage = (event) => {
      this._onMessage(event);
    };
    ws.onerror = () => {
      // onclose will fire after error for most implementations
    };
    ws.onclose = () => {
      this._connected = false;
      if (this._ws === ws) {
        this._ws = null;
      }
      if (this._desiredConnected) {
        console.warn("[hand_gesture] disconnected; reconnecting…");
        this._scheduleReconnect();
      }
    };
  }

  _onMessage(event) {
    const raw = event?.data;
    let parsed;
    if (typeof raw === "string") {
      try {
        parsed = JSON.parse(raw);
      } catch {
        this._rejectedCount += 1;
        console.warn("[hand_gesture] invalid JSON");
        return;
      }
    } else if (raw && typeof raw === "object") {
      parsed = raw;
    } else {
      this._rejectedCount += 1;
      console.warn("[hand_gesture] unexpected message payload");
      return;
    }

    const viewport = this._getViewport ? this._getViewport() : null;
    const handEvent = parseHandEvent(parsed, viewport);
    if (!handEvent) {
      this._rejectedCount += 1;
      if (this._rejectedCount <= 3) {
        console.warn("[hand_gesture] rejected HandEvent", parsed);
      }
      return;
    }

    this._receivedCount += 1;
    this._lastEventType = handEvent.type;
    try {
      this._handInput.emit(handEvent);
    } catch (err) {
      console.warn("[hand_gesture] emit failed:", err?.message || err);
    }
  }

  _scheduleReconnect() {
    if (!this._desiredConnected) return;
    if (this._reconnectTimer != null) return;

    const delay = this._currentDelay;
    this._reconnectTimer = setTimeout(() => {
      this._reconnectTimer = null;
      this._currentDelay = Math.min(
        this._currentDelay * 2,
        this._maxReconnectDelayMs
      );
      this._openSocket();
    }, delay);
  }

  _clearReconnectTimer() {
    if (this._reconnectTimer != null) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
    }
  }

  _closeSocket() {
    if (!this._ws) return;
    const ws = this._ws;
    this._detachSocket(ws);
    this._ws = null;
    try {
      ws.close();
    } catch {
      // ignore
    }
  }

  _detachSocket(ws) {
    ws.onopen = null;
    ws.onmessage = null;
    ws.onerror = null;
    ws.onclose = null;
  }
}
