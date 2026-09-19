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

  it("projects normalized coords to scene pixels (y flipped)", () => {
    const event = parseHandEvent(
      {
        type: "pinch.start",
        hand_id: "Right",
        position: { x: 0.5, y: 0.25 },
      },
      { width: 1000, height: 800 }
    );
    // y_bottom=0.25 → y_top = (1-0.25)*800 = 600
    assert.deepEqual(event.position, { x: 500, y: 600 });
  });

  it("projects move delta with y flip", () => {
    const event = parseHandEvent(
      {
        type: "hand.move",
        hand_id: "Right",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      },
      { width: 1000, height: 800 }
    );
    assert.deepEqual(event.position, { x: 500, y: 400 });
    assert.deepEqual(event.delta, { x: 10, y: -16 });
  });

  it("accepts wire rotate with delta_rotation", () => {
    const event = parseHandEvent({
      type: "hand.rotate",
      hand_id: "Left",
      delta_rotation: 0.12,
    });
    assert.deepEqual(event, {
      type: "hand.rotate",
      handId: "Left",
      deltaRotation: 0.12,
    });
  });

  it("parses resize.start wire format", () => {
    const event = parseHandEvent({
      type: "resize.start",
      owner_hand_id: "Right",
      helper_hand_id: "Left",
      position: { x: 0.3, y: 0.5 },
    });
    assert.deepEqual(event, {
      type: "resize.start",
      ownerHandId: "Right",
      helperHandId: "Left",
      position: { x: 0.3, y: 0.5 },
    });
  });

  it("parses resize.move with projection", () => {
    const event = parseHandEvent(
      {
        type: "resize.move",
        owner_hand_id: "Right",
        helper_hand_id: "Left",
        position: { x: 0.5, y: 0.5 },
        delta_position: { x: 0.01, y: 0.02 },
      },
      { width: 1000, height: 800 }
    );
    assert.equal(event.type, "resize.move");
    assert.deepEqual(event.position, { x: 500, y: 400 });
    assert.deepEqual(event.delta, { x: 10, y: -16 });
  });

  it("parses resize.end without position", () => {
    const event = parseHandEvent({
      type: "resize.end",
      owner_hand_id: "Right",
      helper_hand_id: "Left",
    });
    assert.deepEqual(event, {
      type: "resize.end",
      ownerHandId: "Right",
      helperHandId: "Left",
    });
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

  it("forwards wire-format messages projected to handInput.emit", () => {
    const received = [];
    handInput.onEvent((e) => received.push(e));
    const client = createClient({
      getViewport: () => ({ width: 1000, height: 800 }),
    });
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
    assert.deepEqual(received[0].delta, { x: 10, y: -16 });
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
