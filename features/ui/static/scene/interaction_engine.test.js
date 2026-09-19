import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { Scene } from "./scene.js";
import { FakeHandInput } from "./fake_hand_input.js";
import { InteractionEngine } from "./interaction_engine.js";

function createMockElement(tag) {
  return {
    tagName: String(tag).toUpperCase(),
    className: "",
    dataset: {},
    style: {},
    textContent: "",
    parentNode: null,
    classList: {
      _set: new Set(),
      toggle(name, force) {
        if (force) this._set.add(name);
        else if (force === false) this._set.delete(name);
      },
    },
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    },
  };
}

function createMockRoot() {
  const children = [];
  return {
    children,
    appendChild(el) {
      el.parentNode = this;
      children.push(el);
    },
    removeChild(el) {
      const i = children.indexOf(el);
      if (i >= 0) children.splice(i, 1);
      el.parentNode = null;
    },
  };
}

function setup() {
  const scene = new Scene({
    root: createMockRoot(),
    createElement: createMockElement,
  });
  const handInput = new FakeHandInput();
  const engine = new InteractionEngine({ handInput, scene });
  return { scene, handInput, engine };
}

describe("InteractionEngine", () => {
  it("pinch.start hits → grab; second pinch does not steal", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    scene.spawn({
      type: "cube",
      id: "b",
      interactive: true,
      position: { x: 200, y: 200 },
    });

    handInput.emit({
      type: "pinch.start",
      handId: "Left",
      position: { x: 10, y: 10 },
    });
    assert.deepEqual(engine.grabState, { handId: "Left", objectId: "a" });

    handInput.emit({
      type: "pinch.start",
      handId: "Right",
      position: { x: 210, y: 210 },
    });
    assert.equal(engine.grabState.objectId, "a");
  });

  it("pinch.start miss is a no-op", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    handInput.emit({
      type: "pinch.start",
      handId: "Left",
      position: { x: 500, y: 500 },
    });
    assert.equal(engine.grabState, null);
  });

  it("owner hand.move translates by delta", () => {
    const { scene, handInput } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 15, y: 25 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 25, y: 30 },
      },
    ]);
    assert.deepEqual(obj.position, { x: 35, y: 50 });
  });

  it("helper hand.move does not translate", () => {
    const { scene, handInput } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 15, y: 25 } },
      {
        type: "hand.move",
        handId: "Right",
        position: { x: 100, y: 100 },
        delta: { x: 50, y: 50 },
      },
    ]);
    assert.deepEqual(obj.position, { x: 10, y: 20 });
  });

  it("resize.start latches corner; resize.move follows helper", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });

    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 120, y: 120 } },
      {
        type: "resize.start",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 195, y: 195 },
      },
      {
        type: "resize.move",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
    ]);

    assert.equal(engine.resizeState?.corner, "br");
    assert.equal(obj.width, 150);
    assert.equal(obj.height, 140);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("resize.start without grab is ignored", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });
    handInput.emit({
      type: "resize.start",
      ownerHandId: "Left",
      helperHandId: "Right",
      position: { x: 90, y: 90 },
    });
    assert.equal(engine.resizeState, null);
    assert.equal(obj.width, 100);
  });

  it("resize.end clears resize; owner grab remains", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 10, y: 10 } },
      {
        type: "resize.start",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 90, y: 90 },
      },
      {
        type: "resize.end",
        ownerHandId: "Left",
        helperHandId: "Right",
      },
    ]);
    assert.equal(engine.resizeState, null);
    assert.equal(engine.grabState?.objectId, "a");
  });

  it("pinch.end(owner) releases grab and resize", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 10, y: 10 } },
      {
        type: "resize.start",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 90, y: 90 },
      },
      { type: "pinch.end", handId: "Left", position: { x: 10, y: 10 } },
    ]);
    assert.equal(engine.grabState, null);
    assert.equal(engine.resizeState, null);
  });

  it("pinch.end(owner) calls onRelease", () => {
    const { scene, handInput } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    let releases = 0;
    obj.onRelease = () => {
      releases += 1;
    };
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 10, y: 10 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 30, y: 40 },
      },
      { type: "pinch.end", handId: "Left", position: { x: 40, y: 50 } },
    ]);
    assert.equal(releases, 1);
    assert.deepEqual(obj.position, { x: 30, y: 40 });
  });

  it("resize.end calls onScale", () => {
    const { scene, handInput } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });
    let scales = 0;
    obj.onScale = () => {
      scales += 1;
    };
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 120, y: 120 } },
      {
        type: "resize.start",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 195, y: 195 },
      },
      {
        type: "resize.move",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
      {
        type: "resize.end",
        ownerHandId: "Left",
        helperHandId: "Right",
      },
    ]);
    assert.equal(scales, 1);
    assert.equal(obj.width, 150);
  });

  it("hand.rotate is ignored", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 10, y: 10 } },
      { type: "hand.rotate", handId: "Left", deltaRotation: 1 },
    ]);
    assert.equal(engine.grabState?.objectId, "a");
    assert.equal(obj.width, 100);
  });

  it("hover follows pointer for feedback", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    handInput.emit({
      type: "hand.move",
      handId: "Left",
      position: { x: 10, y: 10 },
      delta: { x: 0, y: 0 },
    });
    assert.equal(engine.hoverObjectId, "a");
    assert.equal(obj.hovered, true);
  });
});
