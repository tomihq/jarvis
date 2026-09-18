import { describe, it, beforeEach, afterEach, mock } from "node:test";
import assert from "node:assert/strict";
import {
  HandGestureClient,
  parseHandEvent,
} from "./hand_gesture_client.js";
import { FakeHandInput } from "../scene/fake_hand_input.js";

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

  it("parses hand.rotate", () => {
    const event = parseHandEvent({
      type: "hand.rotate",
      handId: "left",
      deltaRotation: 0.12,
    });
    assert.deepEqual(event, {
      type: "hand.rotate",
      handId: "left",
      deltaRotation: 0.12,
    });
  });

  it("parses pinch.start", () => {
    const event = parseHandEvent({
      type: "pinch.start",
      handId: "right",
      position: { x: 5, y: 6 },
    });
    assert.deepEqual(event, {
      type: "pinch.start",
      handId: "right",
      position: { x: 5, y: 6 },
    });
  });

  it("parses pinch.end", () => {
    const event = parseHandEvent({
      type: "pinch.end",
      handId: "right",
      position: { x: 5, y: 6 },
    });
    assert.equal(event.type, "pinch.end");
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
    if (this.onopen) this.onopen();
  }

  receive(data) {
    if (this.onmessage) {
      this.onmessage({ data });
    }
  }

  close() {
    this.closeCalls += 1;
    this.readyState = MockWebSocket.CLOSED;
    if (this.onclose) this.onclose();
  }

  static reset() {
    MockWebSocket.instances = [];
  }
}

describe("HandGestureClient", () => {
  /** @type {FakeHandInput} */
  let handInput;
  /** @type {ReturnType<typeof mock.timers.enable> | null} */
  let timersEnabled = false;

  beforeEach(() => {
    MockWebSocket.reset();
    handInput = new FakeHandInput();
  });

  afterEach(() => {
    if (timersEnabled) {
      mock.timers.reset();
      timersEnabled = false;
    }
  });

  function createClient(overrides = {}) {
    return new HandGestureClient({
      handInput,
      WebSocketImpl: MockWebSocket,
      reconnectDelayMs: 100,
      maxReconnectDelayMs: 400,
      ...overrides,
    });
  }

  it("forwards valid messages to handInput.emit", () => {
    const received = [];
    handInput.onEvent((e) => received.push(e));
    const client = createClient();
    client.connect();
    const ws = MockWebSocket.instances[0];
    ws.open();
    ws.receive(
      JSON.stringify({
        type: "hand.move",
        handId: "right",
        position: { x: 1, y: 2 },
        delta: { x: 3, y: 4 },
      })
    );
    assert.equal(received.length, 1);
    assert.equal(received[0].type, "hand.move");
    assert.deepEqual(received[0].delta, { x: 3, y: 4 });
    client.disconnect();
  });

  it("rejects invalid JSON without emitting or throwing", () => {
    const received = [];
    handInput.onEvent((e) => received.push(e));
    const client = createClient();
    client.connect();
    MockWebSocket.instances[0].open();
    assert.doesNotThrow(() => {
      MockWebSocket.instances[0].receive("not-json{");
    });
    assert.equal(received.length, 0);
    client.disconnect();
  });

  it("rejects unknown events without emitting", () => {
    const received = [];
    handInput.onEvent((e) => received.push(e));
    const client = createClient();
    client.connect();
    MockWebSocket.instances[0].open();
    MockWebSocket.instances[0].receive(
      JSON.stringify({ type: "unknown", handId: "right" })
    );
    assert.equal(received.length, 0);
    client.disconnect();
  });

  it("uses configurable host and port in url", () => {
    const client = createClient({ host: "10.0.0.2", port: 9001 });
    assert.equal(client.url, "ws://10.0.0.2:9001");
    client.connect();
    assert.equal(MockWebSocket.instances[0].url, "ws://10.0.0.2:9001");
    client.disconnect();
  });

  it("defaults to 127.0.0.1:8766", () => {
    const client = createClient();
    assert.equal(client.url, "ws://127.0.0.1:8766");
  });

  it("connect is idempotent while CONNECTING/OPEN", () => {
    const client = createClient();
    client.connect();
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);
    MockWebSocket.instances[0].open();
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);
    client.disconnect();
  });

  it("reconnects after close with backoff", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    timersEnabled = true;

    const client = createClient({
      reconnectDelayMs: 100,
      maxReconnectDelayMs: 400,
    });
    client.connect();
    assert.equal(MockWebSocket.instances.length, 1);

    // Simulate remote close (detach handlers before close so client schedules reconnect)
    const first = MockWebSocket.instances[0];
    first.readyState = MockWebSocket.CLOSED;
    if (first.onclose) first.onclose();

    assert.equal(MockWebSocket.instances.length, 1);
    mock.timers.tick(100);
    assert.equal(MockWebSocket.instances.length, 2);

    // Close again → next delay doubles to 200
    const second = MockWebSocket.instances[1];
    second.readyState = MockWebSocket.CLOSED;
    if (second.onclose) second.onclose();
    mock.timers.tick(200);
    assert.equal(MockWebSocket.instances.length, 3);

    client.disconnect();
  });

  it("disconnect clears reconnect timer and does not reconnect", () => {
    mock.timers.enable({ apis: ["setTimeout"] });
    timersEnabled = true;

    const client = createClient({ reconnectDelayMs: 100 });
    client.connect();
    const first = MockWebSocket.instances[0];
    first.readyState = MockWebSocket.CLOSED;
    if (first.onclose) first.onclose();

    client.disconnect();
    mock.timers.tick(500);
    assert.equal(MockWebSocket.instances.length, 1);
    assert.ok(first.closeCalls >= 1 || first.readyState === MockWebSocket.CLOSED);
  });

  it("disconnect closes socket and clears handlers", () => {
    const client = createClient();
    client.connect();
    const ws = MockWebSocket.instances[0];
    ws.open();
    client.disconnect();
    assert.equal(ws.closeCalls, 1);
    assert.equal(ws.onmessage, null);
    assert.equal(client._ws, null);
  });
});
