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
      type: "grab.start",
      handId: "Left",
      position: { x: 10, y: 10 },
    });
    handInput.emit({
      type: "grab.start",
      handId: "Right",
      position: { x: 210, y: 210 },
    });
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.equal(engine.getGrab("Right")?.objectId, "b");
    assert.equal(engine.grabState, null);
  });

  it("second pinch on same object helps resize; does not steal owner", () => {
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
    assert.equal(engine.getPinch("Left")?.objectId, "a");
    assert.equal(engine.getGrab("Left"), null);

    handInput.emit({
      type: "pinch.start",
      handId: "Right",
      position: { x: 190, y: 150 },
    });
    assert.equal(engine.getPinch("Right"), null);
    assert.equal(engine.getPinch("Left")?.objectId, "a");
    assert.ok(engine.resizeState);
    assert.equal(engine.resizeState.ownerHandId, "Left");
    assert.equal(engine.resizeState.helperHandId, "Right");
    assert.equal(engine.resizeState.objectId, "a");
    assert.equal(obj.activeCorner, "br");
  });

  it("fist owner + second pinch derives resize; helper cursor corner-follows", () => {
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
      { type: "grab.start", handId: "Left", position: { x: 120, y: 120 } },
      {
        type: "pinch.start",
        handId: "Right",
        position: { x: 195, y: 195 },
      },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
    ]);

    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.equal(engine.resizeState?.ownerHandId, "Left");
    assert.equal(engine.resizeState?.helperHandId, "Right");
    assert.equal(engine.resizeState?.corner, "br");
    assert.equal(obj.width, 155);
    assert.equal(obj.height, 145);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("two grabbed objects move independently via grab.move", () => {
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
      { type: "grab.start", handId: "Left", position: { x: 10, y: 10 } },
      { type: "grab.start", handId: "Right", position: { x: 210, y: 210 } },
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 30, y: 40 },
      },
      {
        type: "grab.move",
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

  it("hand.move does not translate an active grab", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    handInput.play([
      { type: "grab.start", handId: "Left", position: { x: 15, y: 25 } },
      {
        type: "hand.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 25, y: 25 },
      },
    ]);
    assert.equal(engine.getGrab("Left")?.objectId, "a");
    assert.deepEqual(obj.position, { x: 10, y: 20 });
  });

  it("helper pinch.move drives resize after second pinch on owned object", () => {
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
        type: "pinch.move",
        handId: "Right",
        position: { x: 320, y: 280 },
        delta: { x: 30, y: 30 },
      },
    ]);

    assert.ok(engine.resizeState);
    assert.equal(engine.getPinch("Left")?.objectId, "a");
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
    assert.equal(engine.getPinch("Left"), null);
    assert.equal(engine.grabState, null);
  });

  it("grab.start miss is a no-op", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    handInput.emit({
      type: "grab.start",
      handId: "Left",
      position: { x: 500, y: 500 },
    });
    assert.equal(engine.grabState, null);
  });

  it("overlapping grab prefers higher zIndex", () => {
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
    bottom.zIndex = 50;
    top.zIndex = 10;
    bottom.render();
    top.render();

    handInput.emit({
      type: "grab.start",
      handId: "Left",
      position: { x: 20, y: 20 },
    });
    assert.equal(engine.grabState?.objectId, "bottom");
    assert.ok(bottom.zIndex > top.zIndex);
  });

  it("grab raises object so later overlapping grab still hits it", () => {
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
      type: "grab.start",
      handId: "Left",
      position: { x: 5, y: 5 },
    });
    assert.equal(engine.grabState?.objectId, "a");
    assert.ok(a.zIndex > b.zIndex);
    handInput.emit({
      type: "grab.end",
      handId: "Left",
      position: { x: 5, y: 5 },
    });

    b.position = { x: 0, y: 0 };
    b.render();
    handInput.emit({
      type: "grab.start",
      handId: "Right",
      position: { x: 20, y: 20 },
    });
    assert.equal(engine.grabState?.objectId, "a");
  });

  it("grab.move follows cursor with grab offset", () => {
    const { scene, handInput, engine } = setup();
    const obj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    handInput.play([
      { type: "grab.start", handId: "Left", position: { x: 15, y: 25 } },
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 25, y: 25 },
      },
    ]);
    assert.deepEqual(engine.grabState?.offset, { x: 5, y: 5 });
    assert.deepEqual(obj.position, { x: 35, y: 45 });
  });

  it("helper palm move does not translate pinch-owned object", () => {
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
      { type: "grab.start", handId: "Left", position: { x: 150, y: 140 } },
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 200, y: 180 },
        delta: { x: 999, y: -50 },
      },
    ]);
    assert.deepEqual(obj.position, { x: 150, y: 140 });
    assert.equal(obj.containsPoint({ x: 200, y: 180 }), true);
  });

  it("second pinch latches corner; pinch.move follows helper with offset", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 195, y: 195 },
      },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
    ]);

    assert.equal(engine.resizeState?.corner, "br");
    assert.deepEqual(engine.resizeState?.offset, { x: -5, y: -5 });
    assert.equal(obj.width, 155);
    assert.equal(obj.height, 145);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("second pinch outside the box is ignored", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 210, y: 210 },
      },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 250, y: 250 },
        delta: { x: 40, y: 40 },
      },
    ]);

    assert.equal(engine.resizeState, null);
    assert.equal(obj.width, 100);
    assert.equal(obj.height, 100);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("first helper pinch.move does not teleport corner", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 190, y: 205 },
      },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 190, y: 205 },
        delta: { x: 0, y: 0 },
      },
    ]);

    assert.equal(obj.width, 100);
    assert.equal(obj.height, 100);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("pinch.end(helper) clears resize; owner pinch remains", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 90, y: 90 },
      },
      { type: "pinch.end", handId: "Right", position: { x: 90, y: 90 } },
    ]);
    assert.equal(engine.resizeState, null);
    assert.equal(engine.getPinch("Left")?.objectId, "a");
  });

  it("pinch.end(owner) releases pinch and resize", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 90, y: 90 },
      },
      { type: "pinch.end", handId: "Left", position: { x: 10, y: 10 } },
    ]);
    assert.equal(engine.getPinch("Left"), null);
    assert.equal(engine.resizeState, null);
  });

  it("grab.end calls onRelease", () => {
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
      { type: "grab.start", handId: "Left", position: { x: 10, y: 10 } },
      {
        type: "grab.move",
        handId: "Left",
        position: { x: 40, y: 50 },
        delta: { x: 30, y: 40 },
      },
      { type: "grab.end", handId: "Left", position: { x: 40, y: 50 } },
    ]);
    assert.equal(releases, 1);
    assert.deepEqual(obj.position, { x: 30, y: 40 });
  });

  it("pinch.end(helper) calls onScale", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 195, y: 195 },
      },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
      { type: "pinch.end", handId: "Right", position: { x: 250, y: 240 } },
    ]);
    assert.equal(scales, 1);
    assert.equal(obj.width, 155);
  });

  it("bimanual resize sets activeCorner; helper end clears it", () => {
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
        type: "pinch.start",
        handId: "Right",
        position: { x: 195, y: 195 },
      },
    ]);
    assert.equal(obj.activeCorner, "br");
    handInput.emit({
      type: "pinch.end",
      handId: "Right",
      position: { x: 195, y: 195 },
    });
    assert.equal(obj.activeCorner, null);
    assert.equal(obj.grabbed, false);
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
      { type: "grab.start", handId: "Left", position: { x: 60, y: 60 } },
      {
        type: "grab.move",
        handId: "Left",
        position: { x: -100, y: -100 },
        delta: { x: -160, y: -160 },
      },
    ]);
    assert.equal(obj.position.x, 48);
    assert.equal(obj.position.y, 48);
  });

  it("solo Left pinch stretches tl (−x/−y); Right stretches br", () => {
    const { scene, handInput } = setup();
    const leftObj = scene.spawn({
      type: "cube",
      id: "a",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Left", position: { x: 105, y: 105 } },
      {
        type: "pinch.move",
        handId: "Left",
        position: { x: 50, y: 40 },
        delta: { x: -55, y: -65 },
      },
      { type: "pinch.end", handId: "Left", position: { x: 50, y: 40 } },
    ]);
    // offset (5,5); target (45,35) → tl moves, br fixed at (200,200)
    assert.deepEqual(leftObj.position, { x: 45, y: 35 });
    assert.equal(leftObj.width, 155);
    assert.equal(leftObj.height, 165);

    const rightObj = scene.spawn({
      type: "cube",
      id: "b",
      interactive: true,
      position: { x: 100, y: 100 },
      width: 100,
      height: 100,
    });
    handInput.play([
      { type: "pinch.start", handId: "Right", position: { x: 195, y: 195 } },
      {
        type: "pinch.move",
        handId: "Right",
        position: { x: 250, y: 240 },
        delta: { x: 55, y: 45 },
      },
    ]);
    assert.equal(rightObj.width, 155);
    assert.equal(rightObj.height, 145);
    assert.deepEqual(rightObj.position, { x: 100, y: 100 });
  });

  it("Right owner + Left helper resizes tl (−x/−y)", () => {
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
      { type: "grab.start", handId: "Right", position: { x: 150, y: 150 } },
      {
        type: "pinch.start",
        handId: "Left",
        position: { x: 110, y: 110 },
      },
      {
        type: "pinch.move",
        handId: "Left",
        position: { x: 60, y: 50 },
        delta: { x: -50, y: -60 },
      },
    ]);

    assert.equal(engine.resizeState?.corner, "tl");
    assert.equal(engine.resizeState?.helperHandId, "Left");
    // latch at (110,110), tl=(100,100), offset=(10,10);
    // target=(50,40) → left=50 top=40, br fixed
    assert.deepEqual(obj.position, { x: 50, y: 40 });
    assert.equal(obj.width, 150);
    assert.equal(obj.height, 160);
  });

  it("hover follows palm pointer for feedback", () => {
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
