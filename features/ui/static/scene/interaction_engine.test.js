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

function createMockRoot(size = {}) {
  const children = [];
  return {
    children,
    clientWidth: size.width ?? 0,
    clientHeight: size.height ?? 0,
    offsetWidth: size.width ?? 0,
    offsetHeight: size.height ?? 0,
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
  it("each hand can grab a different object at once", () => {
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
    handInput.emit({
      type: "pinch.start",
      handId: "Right",
      position: { x: 210, y: 210 },
    });
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.equal(engine.getGrab("Right")?.objectId, "b");
    assert.equal(engine.grabState, null); // two grabs → no sole grabState
  });

  it("second hand on same object helps resize; does not steal grab", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 200,
      height: 160,
    });

    handInput.emit({
      type: "pinch.start",
      handId: "Left",
      position: { x: 40, y: 40 },
    });
    assert.equal(engine.getGrab("Left")?.objectId, "a");

    handInput.emit({
      type: "pinch.start",
      handId: "Right",
      position: { x: 190, y: 150 },
    });
    assert.equal(engine.getGrab("Right"), null);
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.ok(engine.resizeState);
    assert.equal(engine.resizeState.ownerHandId, "Left");
    assert.equal(engine.resizeState.helperHandId, "Right");
    assert.equal(engine.resizeState.objectId, "a");
    assert.equal(obj.activeCorner, "br");
  });

  it("two grabbed objects move independently", () => {
    const { scene, handInput, engine } = setup();
    const a = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    const b = scene.spawn({
      type: "cube",
      id: "b",
      interactive: true,
      position: { x: 200, y: 200 },
    });

    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 10, y: 10 } },
      { type: "pinch.start", handId: "Right", position: { x: 210, y: 210 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 30, y: 40 },
      },
      {
        type: "hand.move",
        handId: "Right",
        position: { x: 250, y: 260 },
        delta: { x: 40, y: 50 },
      },
    ]);

    assert.deepEqual(a.position, { x: 30, y: 40 });
    assert.deepEqual(b.position, { x: 240, y: 250 });
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.equal(engine.getGrab("Right")?.objectId, "b");
  });

  it("helper hand.move drives resize after pinch on owned object", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 200,
      height: 160,
    });

    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 120, y: 120 } },
      { type: "pinch.start", handId: "Right", position: { x: 290, y: 250 } },
      {
        type: "hand.move",
        handId: "Right",
        position: { x: 320, y: 280 },
        delta: { x: 30, y: 30 },
      },
    ]);

    assert.ok(engine.resizeState);
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.equal(obj.width, 230);
    assert.equal(obj.height, 190);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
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

  it("overlapping pinch prefers higher zIndex", () => {
    const { scene, handInput, engine } = setup();
    const bottom = scene.spawn({
      type: "cube",
      id: "bottom",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    const top = scene.spawn({
      type: "cube",
      id: "top",
      interactive: true,
      position: { x: 10, y: 10 },
    });
    // Force stack contrary to spawn order: bottom sits above.
    bottom.zIndex = 50;
    top.zIndex = 10;
    bottom.render();
    top.render();

    handInput.emit({
      type: "pinch.start",
      handId: "Left",
      position: { x: 20, y: 20 },
    });
    assert.equal(engine.grabState?.objectId, "bottom");
    assert.ok(bottom.zIndex > top.zIndex);
  });

  it("grab raises object so later overlapping pinch still hits it", () => {
    const { scene, handInput, engine } = setup();
    const a = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    const b = scene.spawn({
      type: "cube",
      id: "b",
      interactive: true,
      position: { x: 100, y: 100 },
    });
    a.zIndex = 10;
    b.zIndex = 20;
    a.render();
    b.render();

    handInput.emit({
      type: "pinch.start",
      handId: "Left",
      position: { x: 5, y: 5 },
    });
    assert.equal(engine.grabState?.objectId, "a");
    assert.ok(a.zIndex > b.zIndex);
    handInput.emit({
      type: "pinch.end",
      handId: "Left",
      position: { x: 5, y: 5 },
    });

    // b overlaps a, but a stayed on top after the grab.
    b.position = { x: 0, y: 0 };
    b.render();
    handInput.emit({
      type: "pinch.start",
      handId: "Right",
      position: { x: 20, y: 20 },
    });
    assert.equal(engine.grabState?.objectId, "a");
  });

  it("owner hand.move follows cursor with grab offset", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    handInput.play([
      // pinch at (15,25) → offset (5, 5)
      { type: "pinch.start", handId: "Left", position: { x: 15, y: 25 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 25, y: 25 },
      },
    ]);
    assert.deepEqual(engine.grabState?.offset, { x: 5, y: 5 });
    // position = cursor − offset = (35, 45)
    assert.deepEqual(obj.position, { x: 35, y: 45 });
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

  it("grab keeps box under cursor (no drift from delta integrate)", () => {
    const { scene, handInput } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 150, y: 140 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 200, y: 180 },
        // Deliberately wrong/noisy delta — absolute follow must ignore it
        delta: { x: 999, y: -50 },
      },
    ]);
    // offset = (50, 40); position = (150, 140)
    assert.deepEqual(obj.position, { x: 150, y: 140 });
    assert.equal(obj.containsPoint({ x: 200, y: 180 }), true);
  });

  it("resize.start latches corner; resize.move follows helper with offset", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });

    // br = (200,200); start at (195,195) → offset (-5,-5)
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
    assert.deepEqual(engine.resizeState?.offset, { x: -5, y: -5 });
    // target = (250,240) - (-5,-5) = (255,245)
    assert.equal(obj.width, 155);
    assert.equal(obj.height, 145);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("resize.start outside the box is ignored", () => {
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
        // Just outside br — old 96px halo would have accepted this
        position: { x: 210, y: 210 },
      },
      {
        type: "resize.move",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 250, y: 250 },
        delta: { x: 40, y: 40 },
      },
    ]);

    assert.equal(engine.resizeState, null);
    assert.equal(obj.width, 100);
    assert.equal(obj.height, 100);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("resize.start far from every corner is ignored", () => {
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
        position: { x: 400, y: 400 },
      },
      {
        type: "resize.move",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 450, y: 450 },
        delta: { x: 50, y: 50 },
      },
    ]);

    assert.equal(engine.resizeState, null);
    assert.equal(obj.width, 100);
    assert.equal(obj.height, 100);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("resize.first move does not teleport corner to helper", () => {
    const { scene, handInput } = setup();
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
        position: { x: 190, y: 205 },
      },
      {
        // Same position as start → geometry unchanged (offset cancels teleport)
        type: "resize.move",
        ownerHandId: "Left",
        helperHandId: "Right",
        position: { x: 190, y: 205 },
        delta: { x: 0, y: 0 },
      },
    ]);

    assert.equal(obj.width, 100);
    assert.equal(obj.height, 100);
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
    // offset (10,10); position = (30, 40)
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
    assert.equal(obj.width, 155);
  });

  it("resize.start sets activeCorner; resize.end clears it", () => {
    const { scene, handInput } = setup();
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
    ]);
    assert.equal(obj.grabbed, true);
    assert.equal(obj.activeCorner, "br");
    handInput.emit({
      type: "resize.end",
      ownerHandId: "Left",
      helperHandId: "Right",
    });
    assert.equal(obj.activeCorner, null);
    assert.equal(obj.grabbed, true);
  });

  it("drag clamps widgets away from viewport edges", () => {
    const scene = new Scene({
      root: createMockRoot({ width: 400, height: 300 }),
      createElement: createMockElement,
    });
    const handInput = new FakeHandInput();
    new InteractionEngine({ handInput, scene });
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 50, y: 50 },
      width: 80,
      height: 60,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 60, y: 60 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: -100, y: -100 },
        delta: { x: -160, y: -160 },
      },
    ]);
    assert.equal(obj.position.x, 48);
    assert.equal(obj.position.y, 48);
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
    assert.deepEqual(engine.hoverObjectIds, ["a"]);
    assert.equal(obj.hovered, true);
  });

  it("each free hand can highlight a different object", () => {
    const { scene, handInput, engine } = setup();
    const a = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    const b = scene.spawn({
      type: "cube",
      id: "b",
      interactive: true,
      position: { x: 200, y: 200 },
    });

    handInput.emit({
      type: "hand.move",
      handId: "Left",
      position: { x: 10, y: 10 },
      delta: { x: 0, y: 0 },
    });
    handInput.emit({
      type: "hand.move",
      handId: "Right",
      position: { x: 210, y: 210 },
      delta: { x: 0, y: 0 },
    });

    assert.equal(a.hovered, true);
    assert.equal(b.hovered, true);
    assert.deepEqual(engine.hoverObjectIds.sort(), ["a", "b"]);

    // Right leaves — only a stays highlighted.
    handInput.emit({
      type: "hand.move",
      handId: "Right",
      position: { x: 500, y: 500 },
      delta: { x: 0, y: 0 },
    });
    assert.equal(a.hovered, true);
    assert.equal(b.hovered, false);
    assert.deepEqual(engine.hoverObjectIds, ["a"]);
  });
});
