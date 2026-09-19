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

describe("InteractionEngine grab", () => {
  it("pinch.start over cube grabs it", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    let grabbed = false;
    cube.onGrab = () => {
      grabbed = true;
    };

    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 10, y: 10 },
    });

    assert.deepEqual(engine.grabState, {
      handId: "right",
      objectId: "cube-1",
      offset: { x: 10, y: 10 },
    });
    assert.equal(grabbed, true);
  });

  it("pinch.start far away is a no-op", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 500, y: 500 },
    });

    assert.equal(engine.grabState, null);
  });

  it("grabs using last palm when pinch tip is slightly off the cube", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "hand.move",
        handId: "right",
        position: { x: 40, y: 40 },
        delta: { x: 0, y: 0 },
      },
      {
        // Pinch mid-point outside the 96×96 cube; palm was inside.
        type: "pinch.start",
        handId: "right",
        position: { x: 120, y: 40 },
      },
    ]);

    assert.equal(engine.grabState?.objectId, "cube-1");
    assert.equal(cube.grabbed, true);
  });

  it("grabs when fist closes first then palm enters the cube", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 500, y: 500 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 30, y: 30 },
        delta: { x: -470, y: -470 },
      },
    ]);

    assert.equal(engine.grabState?.objectId, "cube-1");
    assert.equal(cube.grabbed, true);
  });

  it("pinch.end releases grab", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    let released = false;
    cube.onRelease = () => {
      released = true;
    };

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 10, y: 10 },
      },
      {
        type: "pinch.end",
        handId: "right",
        position: { x: 10, y: 10 },
      },
    ]);

    assert.equal(engine.grabState, null);
    assert.equal(released, true);
  });

  it("grab stays sticky until pinch.end even if pointer leaves bounds", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });
    scene.spawn({
      type: "cube",
      id: "cube-2",
      interactive: true,
      position: { x: 200, y: 200 },
    });

    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 10, y: 10 },
    });
    assert.equal(engine.grabState.objectId, "cube-1");

    // Pointer now over cube-2; must not retarget while still grabbing.
    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 210, y: 210 },
    });
    assert.equal(engine.grabState.objectId, "cube-1");
  });

  it("ignores non-interactive objects", () => {
    const { scene, handInput, engine } = setup();
    scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: false,
      position: { x: 0, y: 0 },
    });

    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 10, y: 10 },
    });

    assert.equal(engine.grabState, null);
  });
});

describe("InteractionEngine move", () => {
  it("hand.move follows grabbed object by absolute position", () => {
    const { scene, handInput } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    let moved = false;
    cube.onMove = () => {
      moved = true;
    };

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 15, y: 25 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 25, y: 40 },
        delta: { x: 10, y: 20 },
      },
    ]);

    // offset (5,5) → position = hand - offset
    assert.deepEqual(cube.position, { x: 20, y: 35 });
    assert.equal(cube.element.style.transform, "translate(20px, 35px)");
    assert.equal(moved, true);
  });

  it("hand.move far from objects is a no-op", () => {
    const { scene, handInput } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 10, y: 20 },
    });

    handInput.emit({
      type: "hand.move",
      handId: "right",
      position: { x: 500, y: 500 },
      delta: { x: 50, y: 50 },
    });

    assert.deepEqual(cube.position, { x: 10, y: 20 });
  });

  it("hand.move over object without pinch does not move it", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "hand.move",
        handId: "right",
        position: { x: 20, y: 20 },
        delta: { x: 0, y: 0 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 80, y: 60 },
        delta: { x: 60, y: 40 },
      },
    ]);

    assert.equal(engine.hoverObjectId, "cube-1");
    assert.equal(engine.grabState, null);
    assert.deepEqual(cube.position, { x: 0, y: 0 });
  });

  it("keeps moving after pointer leaves object bounds (sticky grab)", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 10, y: 10 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 400, y: 400 },
        delta: { x: 390, y: 390 },
      },
    ]);

    assert.equal(engine.grabState.objectId, "cube-1");
    assert.deepEqual(cube.position, { x: 390, y: 390 });
  });

  it("pinch.end stops sticky grab; far moves do not drag", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 10, y: 10 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 30, y: 40 },
        delta: { x: 20, y: 30 },
      },
      {
        type: "pinch.end",
        handId: "right",
        position: { x: 30, y: 40 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 500, y: 500 },
        delta: { x: 470, y: 460 },
      },
    ]);

    assert.equal(engine.grabState, null);
    assert.deepEqual(cube.position, { x: 20, y: 30 });
  });

  it("hand.rotate while grabbed scales the figure about its center", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });

    handInput.play([
      {
        type: "pinch.start",
        handId: "right",
        position: { x: 10, y: 10 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 10, y: 10 },
        delta: { x: 0, y: 0 },
      },
      {
        type: "hand.rotate",
        handId: "right",
        deltaRotation: Math.log(1.2) / 0.35,
      },
    ]);

    assert.equal(engine.grabState.objectId, "cube-1");
    assert.ok(Math.abs(cube.width - 120) < 0.01);
    assert.ok(Math.abs(cube.height - 120) < 0.01);
    // Center stayed near (50, 50) → top-left ≈ ( -10, -10 ) after grow
    assert.ok(Math.abs(cube.position.x - -10) < 0.01);
    assert.ok(Math.abs(cube.position.y - -10) < 0.01);
  });

  it("hand.rotate without grab is a no-op", () => {
    const { scene, handInput } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
      width: 100,
      height: 100,
    });

    handInput.emit({
      type: "hand.rotate",
      handId: "right",
      deltaRotation: 0.5,
    });

    assert.equal(cube.width, 100);
    assert.equal(cube.height, 100);
  });
});

describe("InteractionEngine hover", () => {
  it("marks object hovered when hand moves over it", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.emit({
      type: "hand.move",
      handId: "right",
      position: { x: 10, y: 10 },
      delta: { x: 1, y: 0 },
    });

    assert.equal(engine.hoverObjectId, "cube-1");
    assert.equal(cube.hovered, true);
    assert.ok(cube.element.classList._set.has("is-hovered"));
  });

  it("clears hover when hand leaves", () => {
    const { scene, handInput, engine } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.play([
      {
        type: "hand.move",
        handId: "right",
        position: { x: 10, y: 10 },
        delta: { x: 0, y: 0 },
      },
      {
        type: "hand.move",
        handId: "right",
        position: { x: 500, y: 500 },
        delta: { x: 490, y: 490 },
      },
    ]);

    assert.equal(engine.hoverObjectId, null);
    assert.equal(cube.hovered, false);
  });

  it("sets grabbed flag on pinch", () => {
    const { scene, handInput } = setup();
    const cube = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 0, y: 0 },
    });

    handInput.emit({
      type: "pinch.start",
      handId: "right",
      position: { x: 10, y: 10 },
    });
    assert.equal(cube.grabbed, true);
    assert.ok(cube.element.classList._set.has("is-grabbed"));

    handInput.emit({
      type: "pinch.end",
      handId: "right",
      position: { x: 10, y: 10 },
    });
    assert.equal(cube.grabbed, false);
  });
});
