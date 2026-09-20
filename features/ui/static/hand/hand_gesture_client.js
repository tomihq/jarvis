import { HAND_EVENT_TYPES } from "../scene/hand_input.js";

const DEFAULT_HOST = "127.0.0.1";
const DEFAULT_PORT = 8766;
const DEFAULT_RECONNECT_DELAY_MS = 500;
const DEFAULT_MAX_RECONNECT_DELAY_MS = 5000;

/**
 * hand_gesture wire protocol uses snake_case + normalized coords
 * (same axes as the HUD: origin top-left, y down). UI HandEvent uses
 * camelCase + scene pixels.
 *
 * pinch.move / grab.move often omit delta on the wire — position is
 * absolute, so delta defaults to {0,0}. hand.move still requires delta.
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
  const handId = obj.handId ?? obj.hand_id;
  if (!handId || typeof handId !== "string") {
    return null;
  }

  if (
    type === HAND_EVENT_TYPES.PINCH_START ||
    type === HAND_EVENT_TYPES.PINCH_END ||
    type === HAND_EVENT_TYPES.GRAB_START ||
    type === HAND_EVENT_TYPES.GRAB_END
  ) {
    if (!isVec2(obj.position)) return null;
    return {
      type,
      handId,
      position: projectPoint(obj.position, viewport),
    };
  }

  if (
    type === HAND_EVENT_TYPES.PINCH_MOVE ||
    type === HAND_EVENT_TYPES.GRAB_MOVE ||
    type === HAND_EVENT_TYPES.MOVE
  ) {
    if (!isVec2(obj.position)) return null;
    const rawDelta = obj.delta ?? obj.delta_position;
    // pinch/grab moves are absolute; producer often omits delta.
    const delta =
      isVec2(rawDelta)
        ? rawDelta
        : type === HAND_EVENT_TYPES.MOVE
          ? null
          : { x: 0, y: 0 };
    if (!delta) return null;
    return {
      type,
      handId,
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
 * Normalized → scene pixels (same origin: top-left, y down).
 * @param {{ x: number, y: number }} p
 * @param {{ width: number, height: number } | null} viewport
 */
function projectPoint(p, viewport) {
  if (!viewport || !(viewport.width > 0) || !(viewport.height > 0)) {
    return { x: p.x, y: p.y };
  }
  return {
    x: p.x * viewport.width,
    y: p.y * viewport.height,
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
    y: d.y * viewport.height,
  };
}

/**
 * True when the HUD tab is visible and the window has focus.
 * Gestures are suspended otherwise so the front does not consume them.
 *
 * @param {Document | null | undefined} doc
 * @returns {boolean}
 */
export function isPageActive(doc = typeof document !== "undefined" ? document : null) {
  if (!doc) return true;
  if (doc.hidden) return false;
  if (typeof doc.hasFocus === "function" && !doc.hasFocus()) return false;
  return true;
}

/**
 * WebSocket consumer for hand_gesture → HandInput.emit.
 * No Scene / InteractionEngine knowledge.
 *
 * While the browser tab is hidden or unfocused, the socket is closed and
 * inbound gestures are not parsed/emitted (suspended). Focus returns → reconnect.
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
   * @param {() => boolean} [opts.isPageActive] override for tests / custom focus policy
   * @param {Document | null} [opts.document] document used for focus listeners (default: global)
   * @param {Window | null} [opts.window] window used for focus listeners (default: global)
   */
  constructor({
    handInput,
    host = DEFAULT_HOST,
    port = DEFAULT_PORT,
    WebSocketImpl,
    reconnectDelayMs = DEFAULT_RECONNECT_DELAY_MS,
    maxReconnectDelayMs = DEFAULT_MAX_RECONNECT_DELAY_MS,
    getViewport = null,
    isPageActive: isPageActiveFn = null,
    document: documentRef = undefined,
    window: windowRef = undefined,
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
    this._isPageActiveFn =
      typeof isPageActiveFn === "function" ? isPageActiveFn : null;
    this._document =
      documentRef !== undefined
        ? documentRef
        : typeof document !== "undefined"
          ? document
          : null;
    this._window =
      windowRef !== undefined
        ? windowRef
        : typeof window !== "undefined"
          ? window
          : null;

    /** @type {WebSocket | null} */
    this._ws = null;
    this._desiredConnected = false;
    this._suspended = false;
    this._reconnectTimer = null;
    this._currentDelay = reconnectDelayMs;
    this._connected = false;
    this._lastEventType = null;
    this._receivedCount = 0;
    this._rejectedCount = 0;
    this._onFocusChange = () => this._syncFocusState();
    this._focusListenersBound = false;
  }

  get url() {
    return `ws://${this._host}:${this._port}`;
  }

  /** @returns {boolean} */
  get connected() {
    return this._connected;
  }

  /** @returns {boolean} */
  get suspended() {
    return this._suspended;
  }

  connect() {
    this._desiredConnected = true;
    this._bindFocusListeners();
    this._syncFocusState();
  }

  disconnect() {
    this._desiredConnected = false;
    this._unbindFocusListeners();
    this._suspended = false;
    this._clearReconnectTimer();
    this._currentDelay = this._reconnectDelayMs;
    this._connected = false;
    this._closeSocket();
  }

  /** @returns {boolean} */
  _pageIsActive() {
    if (this._isPageActiveFn) return !!this._isPageActiveFn();
    return isPageActive(this._document);
  }

  _bindFocusListeners() {
    if (this._focusListenersBound) return;
    const doc = this._document;
    const win = this._window;
    if (doc?.addEventListener) {
      doc.addEventListener("visibilitychange", this._onFocusChange);
    }
    if (win?.addEventListener) {
      win.addEventListener("focus", this._onFocusChange);
      win.addEventListener("blur", this._onFocusChange);
    }
    this._focusListenersBound = !!(doc?.addEventListener || win?.addEventListener);
  }

  _unbindFocusListeners() {
    if (!this._focusListenersBound) return;
    const doc = this._document;
    const win = this._window;
    if (doc?.removeEventListener) {
      doc.removeEventListener("visibilitychange", this._onFocusChange);
    }
    if (win?.removeEventListener) {
      win.removeEventListener("focus", this._onFocusChange);
      win.removeEventListener("blur", this._onFocusChange);
    }
    this._focusListenersBound = false;
  }

  /**
   * Suspend (close socket, drop gestures) when unfocused; resume on focus.
   */
  _syncFocusState() {
    if (!this._desiredConnected) return;

    const active = this._pageIsActive();
    if (active) {
      if (this._suspended) {
        this._suspended = false;
        console.info("[hand_gesture] resumed (tab focused)");
      }
      this._openSocket();
      return;
    }

    if (!this._suspended) {
      this._suspended = true;
      console.info("[hand_gesture] suspended (tab unfocused)");
    }
    this._clearReconnectTimer();
    this._connected = false;
    this._closeSocket();
  }

  _openSocket() {
    if (!this._desiredConnected) return;
    if (!this._pageIsActive()) {
      this._suspended = true;
      return;
    }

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
      if (this._desiredConnected && !this._suspended) {
        console.warn("[hand_gesture] disconnected; reconnecting…");
        this._scheduleReconnect();
      }
    };
  }

  _onMessage(event) {
    // Belt-and-suspenders: ignore if we somehow still receive while suspended.
    if (this._suspended || !this._pageIsActive()) return;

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
    if (!this._desiredConnected || this._suspended) return;
    if (!this._pageIsActive()) return;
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
