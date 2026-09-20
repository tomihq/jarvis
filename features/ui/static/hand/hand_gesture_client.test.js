import { describe, it, beforeEach, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import {
  HandGestureClient,
  isPageActive,
  parseHandEvent,
} from "./hand_gesture_client.js";
import { FakeHandInput } from "../scene/fake_hand_input.js";

describe("isPageActive", () => {
  it("treats missing document as active (tests / non-browser)", () => {
    assert.equal(isPageActive(null), true);
    assert.equal(isPageActive(undefined), true);
  });

  it("is inactive when document.hidden", () => {
    assert.equal(
      isPageActive({ hidden: true, hasFocus: () => true }),
      false
    );
  });

  it("is inactive when window lacks focus", () => {
    assert.equal(
      isPageActive({ hidden: false, hasFocus: () => false }),
      false
    );
  });

  it("is active when visible and focused", () => {
    assert.equal(
      isPageActive({ hidden: false, hasFocus: () => true }),
      true
    );
  });
});

describe("parseHandEvent", () => {
  it("parses hand.move", () => {
    const event = parseHandEvent({
      type: "hand.move",
      handId: "right",
      position: { x: 10, y: 20 },
      delta: { x: 1, y: -2 },
    });
    assert.deepEqual(event, {
      type: "hand.move",
      handId: "right",
      position: { x: 10, y: 20 },
      delta: { x: 1, y: -2 },
    });
  });

  it("parses pinch.start / pinch.move / pinch.end", () => {
    assert.deepEqual(
      parseHandEvent({
        type: "pinch.start",
        handId: "right",
        position: { x: 5, y: 6 },
      }),
      { type: "pinch.start", handId: "right", position: { x: 5, y: 6 } }
    );
    assert.deepEqual(
      parseHandEvent({
        type: "pinch.move",
        handId: "right",
        position: { x: 7, y: 8 },
        delta: { x: 2, y: 2 },
      }),
      {
        type: "pinch.move",
        handId: "right",
        position: { x: 7, y: 8 },
        delta: { x: 2, y: 2 },
      }
    );
    assert.equal(
      parseHandEvent({
        type: "pinch.end",
        handId: "right",
        position: { x: 5, y: 6 },
      }).type,
      "pinch.end"
    );
  });

  it("parses grab.start / grab.move / grab.end", () => {
    assert.deepEqual(
      parseHandEvent({
        type: "grab.start",
        handId: "left",
        position: { x: 1, y: 2 },
      }),
      { type: "grab.start", handId: "left", position: { x: 1, y: 2 } }
    );
    assert.deepEqual(
      parseHandEvent({
        type: "grab.move",
        hand_id: "Left",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      }),
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 0.5, y: 0.5 },
        delta: { x: 0.01, y: 0.02 },
      }
    );
    assert.equal(
      parseHandEvent({
        type: "grab.end",
        handId: "left",
        position: { x: 1, y: 2 },
      }).type,
      "grab.end"
    );
  });

  it("parses JSON string", () => {
    const event = parseHandEvent(
      JSON.stringify({
        type: "pinch.start",
        handId: "right",
        position: { x: 1, y: 2 },
      })
    );
    assert.equal(event.type, "pinch.start");
  });

  it("rejects invalid JSON string", () => {
    assert.equal(parseHandEvent("{not-json"), null);
  });

  it("rejects unknown type", () => {
    assert.equal(
      parseHandEvent({ type: "wave", handId: "right", position: { x: 0, y: 0 } }),
      null
    );
  });

  it("rejects resize.* (not on wire)", () => {
    assert.equal(
      parseHandEvent({
        type: "resize.start",
        owner_hand_id: "Right",
        helper_hand_id: "Left",
        position: { x: 0.3, y: 0.5 },
      }),
      null
    );
  });

  it("rejects hand.rotate (not emitted)", () => {
    assert.equal(
      parseHandEvent({
        type: "hand.rotate",
        handId: "left",
        deltaRotation: 0.12,
      }),
      null
    );
  });

  it("rejects missing handId", () => {
    assert.equal(
      parseHandEvent({ type: "hand.move", position: { x: 0, y: 0 }, delta: { x: 0, y: 0 } }),
      null
    );
  });

  it("rejects hand.move without delta", () => {
    assert.equal(
      parseHandEvent({
        type: "hand.move",
        handId: "right",
        position: { x: 0, y: 0 },
      }),
      null
    );
  });

  it("accepts hand_gesture wire format (snake_case + delta_position)", () => {
    const event = parseHandEvent({
      type: "hand.move",
      hand_id: "Right",
      position: { x: 0.5, y: 0.25 },
      delta_position: { x: 0.01, y: -0.02 },
    });
    assert.equal(event.type, "hand.move");
    assert.equal(event.handId, "Right");
    assert.deepEqual(event.position, { x: 0.5, y: 0.25 });
    assert.deepEqual(event.delta, { x: 0.01, y: -0.02 });
  });

  it("projects normalized coords to scene pixels (no y flip)", () => {
    const event = parseHandEvent(
      {
        type: "pinch.start",
        hand_id: "Right",
        position: { x: 0.5, y: 0.25 },
      },
      { width: 1000, height: 800 }
    );
    assert.deepEqual(event.position, { x: 500, y: 200 });
  });

  it("projects move delta without y flip", () => {
    const event = parseHandEvent(
      {
        type: "grab.move",
        hand_id: "Right",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      },
      { width: 1000, height: 800 }
    );
    assert.deepEqual(event.position, { x: 500, y: 400 });
    assert.deepEqual(event.delta, { x: 10, y: 16 });
  });

  it("accepts pinch.move / grab.move without delta (wire omits it)", () => {
    assert.deepEqual(
      parseHandEvent({
        type: "pinch.move",
        hand_id: "Left",
        position: { x: 0.8, y: 0.6 },
      }),
      {
        type: "pinch.move",
        handId: "Left",
        position: { x: 0.8, y: 0.6 },
        delta: { x: 0, y: 0 },
      }
    );
    assert.deepEqual(
      parseHandEvent({
        type: "grab.move",
        hand_id: "Left",
        position: { x: 0.85, y: 0.65 },
        fingers_together: false,
      }),
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 0.85, y: 0.65 },
        delta: { x: 0, y: 0 },
      }
    );
  });
});

/** Minimal WebSocket mock for unit tests. */
class MockWebSocket {
  static instances = [];
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  constructor(url) {
    this.url = url;
    this.readyState = MockWebSocket.CONNECTING;
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    this.closeCalls = 0;
    MockWebSocket.instances.push(this);
  }

  open() {
    this.readyState = MockWebSocket.OPEN;
    if (this.onopen) this.onopen({});
  }

  receive(data) {
    if (this.onmessage) {
      this.onmessage({ data });
    }
  }

  close() {
    this.closeCalls += 1;
    this.readyState = MockWebSocket.CLOSED;
    if (this.onclose) this.onclose({});
  }

  static reset() {
    MockWebSocket.instances = [];
  }
}

describe("HandGestureClient", () => {
  beforeEach(() => {
    MockWebSocket.reset();
  });

  afterEach(() => {
    mock.timers.reset();
  });

  function makeClient(overrides = {}) {
    const handInput = new FakeHandInput();
    const client = new HandGestureClient({
      handInput,
      WebSocketImpl: MockWebSocket,
      ...overrides,
    });
    return { client, handInput };
  }

  it("forwards wire-format messages projected to handInput.emit", () => {
    const received = [];
    const { client, handInput } = makeClient({
      getViewport: () => ({ width: 1000, height: 800 }),
    });
    handInput.onEvent((e) => received.push(e));
    client.connect();

    const ws = MockWebSocket.instances[0];
    ws.open();
    ws.receive(
      JSON.stringify({
        type: "hand.move",
        hand_id: "Right",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      })
    );

    assert.equal(received.length, 1);
    assert.equal(received[0].handId, "Right");
    assert.deepEqual(received[0].position, { x: 500, y: 400 });
    assert.deepEqual(received[0].delta, { x: 10, y: 16 });
  });

  it("rejects invalid JSON without emitting or throwing", () => {
    const received = [];
    const { client, handInput } = makeClient();
    handInput.onEvent((e) => received.push(e));
    client.connect();
    MockWebSocket.instances[0].open();
    assert.doesNotThrow(() => {
      MockWebSocket.instances[0].receive("not-json{");
    });
    assert.equal(received.length, 0);
  });

  it("rejects unknown events without emitting", () => {
    const received = [];
    const { client, handInput } = makeClient();
    handInput.onEvent((e) => received.push(e));
    client.connect();
    MockWebSocket.instances[0].open();
    MockWebSocket.instances[0].receive(
      JSON.stringify({ type: "wave", hand_id: "Right", position: { x: 0, y: 0 } })
    );
    assert.equal(received.length, 0);
  });

  it("uses custom host/port", () => {
    const { client } = makeClient({ host: "10.0.0.2", port: 9001 });
    assert.equal(client.url, "ws://10.0.0.2:9001");
    client.connect();
    assert.equal(MockWebSocket.instances[0].url, "ws://10.0.0.2:9001");
  });

  it("defaults to 127.0.0.1:8766", () => {
    const { client } = makeClient();
    assert.equal(client.url, "ws://127.0.0.1:8766");
  });

  it("connect is idempotent while open", () => {
    const { client } = makeClient();
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);
    MockWebSocket.instances[0].open();
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);
  });

  it("reconnects with backoff after close", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    const { client } = makeClient({
      reconnectDelayMs: 100,
      maxReconnectDelayMs: 400,
    });
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);

    const first = MockWebSocket.instances[0];
    first.readyState = MockWebSocket.CLOSED;
    first.onclose?.({});

    assert.equal(MockWebSocket.instances.length, 1);
    mock.timers.tick(100);
    assert.equal(MockWebSocket.instances.length, 2);

    const second = MockWebSocket.instances[1];
    second.readyState = MockWebSocket.CLOSED;
    second.onclose?.({});

    mock.timers.tick(200);
    assert.equal(MockWebSocket.instances.length, 3);
  });

  it("disconnect stops reconnect", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    const { client } = makeClient({ reconnectDelayMs: 100 });
    client.connect();
    const first = MockWebSocket.instances[0];
    first.readyState = MockWebSocket.CLOSED;
    first.onclose?.({});
    client.disconnect();
    mock.timers.tick(500);
    assert.equal(MockWebSocket.instances.length, 1);
    assert.ok(first.closeCalls >= 1 || first.readyState === MockWebSocket.CLOSED);
  });

  it("disconnect closes socket and clears handlers", () => {
    const { client } = makeClient();
    client.connect();
    const ws = MockWebSocket.instances[0];
    ws.open();
    client.disconnect();
    assert.equal(ws.closeCalls, 1);
    assert.equal(ws.onmessage, null);
    assert.equal(client._ws, null);
  });

  it("does not open socket while page is inactive", () => {
    const { client } = makeClient({ isPageActive: () => false });
    client.connect();
    assert.equal(client.suspended, true);
    assert.equal(MockWebSocket.instances.length, 0);
    assert.equal(client.connected, false);
  });

  it("suspends: closes socket and drops messages until focus returns", () => {
    let active = true;
    const received = [];
    const { client, handInput } = makeClient({
      isPageActive: () => active,
    });
    handInput.onEvent((e) => received.push(e));
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);
    const ws = MockWebSocket.instances[0];
    ws.open();

    active = false;
    client._syncFocusState();
    assert.equal(client.suspended, true);
    assert.equal(ws.closeCalls, 1);
    assert.equal(client._ws, null);

    // Emit path is gated even if a message is delivered while suspended.
    client._onMessage({
      data: JSON.stringify({
        type: "hand.move",
        hand_id: "Right",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      }),
    });
    assert.equal(received.length, 0);

    active = true;
    client._syncFocusState();
    assert.equal(client.suspended, false);
    assert.equal(MockWebSocket.instances.length, 2);
    MockWebSocket.instances[1].open();
    MockWebSocket.instances[1].receive(
      JSON.stringify({
        type: "pinch.start",
        hand_id: "Right",
        position: { x: 0.1, y: 0.2 },
      })
    );
    assert.equal(received.length, 1);
    assert.equal(received[0].type, "pinch.start");
  });

  it("does not reconnect while suspended", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    let active = true;
    const { client } = makeClient({
      isPageActive: () => active,
      reconnectDelayMs: 100,
    });
    client.connect();
    const first = MockWebSocket.instances[0];
    first.open();

    active = false;
    client._syncFocusState();
    assert.equal(client.suspended, true);

    mock.timers.tick(500);
    assert.equal(MockWebSocket.instances.length, 1);
  });

  it("binds and unbinds focus listeners on connect/disconnect", () => {
    const listeners = { visibilitychange: [], focus: [], blur: [] };
    const doc = {
      hidden: false,
      hasFocus: () => true,
      addEventListener(type, fn) {
        listeners[type]?.push(fn);
      },
      removeEventListener(type, fn) {
        listeners[type] = (listeners[type] || []).filter((f) => f !== fn);
      },
    };
    const win = {
      addEventListener(type, fn) {
        listeners[type]?.push(fn);
      },
      removeEventListener(type, fn) {
        listeners[type] = (listeners[type] || []).filter((f) => f !== fn);
      },
    };
    const { client } = makeClient({ document: doc, window: win });
    client.connect();
    assert.equal(listeners.visibilitychange.length, 1);
    assert.equal(listeners.focus.length, 1);
    assert.equal(listeners.blur.length, 1);
    client.disconnect();
    assert.equal(listeners.visibilitychange.length, 0);
    assert.equal(listeners.focus.length, 0);
    assert.equal(listeners.blur.length, 0);
  });
});
