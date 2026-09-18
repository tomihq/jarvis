import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { FakeHandInput } from "./fake_hand_input.js";
import { HAND_EVENT_TYPES } from "./hand_input.js";

describe("FakeHandInput", () => {
  it("delivers events to subscribers in order", () => {
    const input = new FakeHandInput();
    /** @type {string[]} */
    const types = [];
    input.onEvent((e) => types.push(e.type));

    input.play([
      {
        type: HAND_EVENT_TYPES.PINCH_START,
        handId: "right",
        position: { x: 10, y: 20 },
      },
      {
        type: HAND_EVENT_TYPES.MOVE,
        handId: "right",
        position: { x: 15, y: 25 },
        delta: { x: 5, y: 5 },
      },
      {
        type: HAND_EVENT_TYPES.PINCH_END,
        handId: "right",
        position: { x: 15, y: 25 },
      },
    ]);

    assert.deepEqual(types, [
      "pinch.start",
      "hand.move",
      "pinch.end",
    ]);
  });

  it("hand.move includes position and delta", () => {
    const input = new FakeHandInput();
    /** @type {import('./hand_input.js').HandEvent | null} */
    let received = null;
    input.onEvent((e) => {
      received = e;
    });

    input.emit({
      type: "hand.move",
      handId: "right",
      position: { x: 40, y: 50 },
      delta: { x: 2, y: -1 },
    });

    assert.ok(received);
    assert.equal(received.type, "hand.move");
    assert.deepEqual(received.position, { x: 40, y: 50 });
    assert.deepEqual(received.delta, { x: 2, y: -1 });
  });

  it("unsubscribe stops delivery", () => {
    const input = new FakeHandInput();
    let count = 0;
    const unsub = input.onEvent(() => {
      count += 1;
    });

    input.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 0, y: 0 },
    });
    unsub();
    input.emit({
      type: "pinch.end",
      handId: "right",
      position: { x: 0, y: 0 },
    });

    assert.equal(count, 1);
  });

  it("rejects malformed events", () => {
    const input = new FakeHandInput();
    assert.throws(
      () => input.emit({ type: "hand.move", handId: "right" }),
      /position/
    );
    assert.throws(
      () =>
        input.emit({
          type: "hand.move",
          handId: "right",
          position: { x: 1, y: 2 },
        }),
      /delta/
    );
    assert.throws(
      () => input.emit({ type: "wave", handId: "right" }),
      /Unknown HandEvent/
    );
  });

  it("accepts hand.rotate shape for future use", () => {
    const input = new FakeHandInput();
    /** @type {import('./hand_input.js').HandEvent | null} */
    let received = null;
    input.onEvent((e) => {
      received = e;
    });
    input.emit({
      type: "hand.rotate",
      handId: "right",
      deltaRotation: 0.12,
    });
    assert.equal(received.type, "hand.rotate");
    assert.equal(received.deltaRotation, 0.12);
  });
});
