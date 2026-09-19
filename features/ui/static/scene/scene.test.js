import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { Scene } from "./scene.js";
import { createObject, knownTypes } from "./object_factory.js";

function createMockElement(tag) {
  const el = {
    tagName: String(tag).toUpperCase(),
    className: "",
    dataset: {},
    style: {},
    textContent: "",
    parentNode: null,
    classList: {
      _set: new Set(),
      toggle(name, force) {
        if (force === undefined) {
          if (this._set.has(name)) this._set.delete(name);
          else this._set.add(name);
        } else if (force) this._set.add(name);
        else this._set.delete(name);
      },
      contains(name) {
        return this._set.has(name);
      },
    },
    remove() {
      if (this.parentNode) {
        this.parentNode.removeChild(this);
      }
    },
  };
  return el;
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

describe("object_factory", () => {
  it("registers cube and widget types", () => {
    assert.ok(knownTypes().includes("cube"));
    assert.ok(knownTypes().includes("widget"));
  });

  it("creates a cube from descriptor", () => {
    const obj = createObject({
      type: "cube",
      id: "c1",
      interactive: true,
      createElement: createMockElement,
    });
    assert.equal(obj.id, "c1");
    assert.equal(obj.type, "cube");
    assert.equal(obj.interactive, true);
  });

  it("creates a widget figure regardless of content kind", () => {
    const spotify = createObject({
      type: "widget",
      id: "w-spotify",
      metadata: { kind: "spotify" },
      createElement: createMockElement,
    });
    const pepe = createObject({
      type: "widget",
      id: "w-pepe",
      metadata: { kind: "pepe" },
      createElement: createMockElement,
    });
    assert.equal(spotify.type, "widget");
    assert.equal(pepe.type, "widget");
    assert.equal(spotify.metadata.kind, "spotify");
    assert.equal(pepe.metadata.kind, "pepe");
    assert.equal(typeof spotify.scaleBy, "function");
    assert.equal(typeof pepe.containsPoint, "function");
  });

  it("rejects unknown types", () => {
    assert.throws(
      () => createObject({ type: "earth", id: "e1" }),
      /Unknown scene object type/
    );
  });
});

describe("SceneObject geometry", () => {
  it("scaleBy grows about center and render writes size", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({
      type: "widget",
      id: "fig-1",
      position: { x: 0, y: 0 },
      width: 300,
      height: 200,
    });
    obj.scaleBy(2);
    assert.equal(obj.width, 600);
    assert.equal(obj.height, 400);
    assert.deepEqual(obj.position, { x: -150, y: -100 });
    obj.render();
    assert.equal(obj.element.style.width, "600px");
    assert.equal(obj.element.style.height, "400px");
  });

  it("resizeFromCorner moves br and keeps opposite fixed", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({
      type: "widget",
      id: "fig-2",
      position: { x: 10, y: 20 },
      width: 300,
      height: 200,
    });
    assert.equal(obj.nearestCorner({ x: 305, y: 215 }), "br");
    obj.resizeFromCorner("br", { x: 360, y: 260 });
    assert.deepEqual(obj.position, { x: 10, y: 20 });
    assert.equal(obj.width, 350);
    assert.equal(obj.height, 240);
  });

  it("hosted widget applies scene width/height to DOM", () => {
    const root = createMockRoot();
    const host = createMockElement("div");
    host.className = "panel media-panel";
    host.offsetWidth = 240;
    host.offsetHeight = 180;
    host.childElementCount = 3;
    const scene = new Scene({ root, createElement: createMockElement });
    const obj = scene.spawn({
      type: "widget",
      id: "widget-media",
      position: { x: 10, y: 20 },
      width: 240,
      height: 180,
      hostElement: host,
      metadata: { kind: "media" },
    });
    assert.equal(obj.type, "widget");
    assert.equal(obj.hosted, true);
    assert.equal(obj.element, host);
    assert.match(String(host.className), /scene-figure/);
    assert.doesNotMatch(String(host.className), /scene-object/);
    assert.equal(host.style.height, "180px");
    assert.equal(host.style.width, "240px");
    assert.equal(host.style.overflow, "hidden");
    assert.equal(host.style.transform, "translate(10px, 20px)");
  });

  it("hosted widget resizeFromCorner changes width and height", () => {
    const root = createMockRoot();
    const host = createMockElement("div");
    host.offsetWidth = 240;
    host.offsetHeight = 180;
    const scene = new Scene({ root, createElement: createMockElement });
    const obj = scene.spawn({
      type: "widget",
      id: "widget-hosted",
      position: { x: 10, y: 20 },
      width: 240,
      height: 180,
      minWidth: 240,
      minHeight: 180,
      hostElement: host,
    });
    obj.resizeFromCorner("br", { x: 310, y: 400 });
    assert.equal(obj.width, 300);
    assert.equal(obj.height, 380);
    assert.deepEqual(obj.position, { x: 10, y: 20 });
    obj.render();
    assert.equal(host.style.width, "300px");
    assert.equal(host.style.height, "380px");
    obj.resizeFromCorner("tl", { x: -40, y: -10 });
    assert.equal(obj.width, 350);
    assert.equal(obj.height, 410);
    assert.deepEqual(obj.position, { x: -40, y: -10 });
  });

  it("hosted widget cannot shrink below content min size", () => {
    const root = createMockRoot();
    const host = createMockElement("div");
    const scene = new Scene({ root, createElement: createMockElement });
    const obj = scene.spawn({
      type: "widget",
      id: "widget-min",
      position: { x: 100, y: 100 },
      width: 300,
      height: 220,
      minWidth: 240,
      minHeight: 180,
      hostElement: host,
    });
    assert.equal(obj.minWidth, 240);
    assert.equal(obj.minHeight, 180);
    // Drag br inward past the content floor
    obj.resizeFromCorner("br", { x: 150, y: 150 });
    assert.equal(obj.width, 240);
    assert.equal(obj.height, 180);
    assert.deepEqual(obj.position, { x: 100, y: 100 });
  });

  it("widget cannot shrink below hand-ergonomics floor 240×160", () => {
    const root = createMockRoot();
    const scene = new Scene({ root, createElement: createMockElement });
    const obj = scene.spawn({
      type: "widget",
      id: "widget-hand-floor",
      position: { x: 100, y: 100 },
      width: 300,
      height: 220,
    });
    assert.equal(obj.minWidth, 240);
    assert.equal(obj.minHeight, 160);
    obj.resizeFromCorner("br", { x: 110, y: 110 });
    assert.equal(obj.width, 240);
    assert.equal(obj.height, 160);
  });
});

describe("Scene", () => {
  it("spawn → get returns the object", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({
      type: "cube",
      id: "cube-1",
      interactive: true,
      position: { x: 10, y: 20 },
    });
    assert.equal(scene.get("cube-1"), obj);
    assert.equal(obj.position.x, 10);
    assert.equal(obj.position.y, 20);
  });

  it("spawn without id generates one", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({ type: "cube", interactive: true });
    assert.ok(obj.id);
    assert.equal(scene.get(obj.id), obj);
  });

  it("update merges metadata and toggles interactive", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    scene.spawn({ type: "cube", id: "c1", interactive: true });
    scene.update("c1", {
      metadata: { label: "box", note: "hi" },
      interactive: false,
    });
    const obj = scene.get("c1");
    assert.equal(obj.interactive, false);
    assert.equal(obj.metadata.label, "box");
    assert.equal(obj.metadata.note, "hi");
  });

  it("remove detaches and drops from scene", () => {
    const root = createMockRoot();
    const scene = new Scene({ root, createElement: createMockElement });
    scene.spawn({ type: "cube", id: "c1" });
    assert.equal(root.children.length, 1);
    assert.equal(scene.remove("c1"), true);
    assert.equal(scene.get("c1"), null);
    assert.equal(root.children.length, 0);
    assert.equal(scene.remove("c1"), false);
  });

  it("interactiveObjects filters non-interactive", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    scene.spawn({ type: "cube", id: "a", interactive: true });
    scene.spawn({ type: "cube", id: "b", interactive: false });
    const list = scene.interactiveObjects();
    assert.equal(list.length, 1);
    assert.equal(list[0].id, "a");
  });

  it("bringToFront raises zIndex above siblings", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const a = scene.spawn({ type: "cube", id: "a" });
    const b = scene.spawn({ type: "cube", id: "b" });
    assert.ok(b.zIndex > a.zIndex);
    scene.bringToFront("a");
    assert.ok(a.zIndex > b.zIndex);
    assert.equal(a.element.style.zIndex, String(a.zIndex));
  });

  it("render sets transform from position", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({
      type: "cube",
      id: "c1",
      position: { x: 40, y: 60 },
    });
    assert.equal(obj.element.style.transform, "translate(40px, 60px)");
    obj.position = { x: 100, y: 5 };
    obj.render();
    assert.equal(obj.element.style.transform, "translate(100px, 5px)");
  });

  it("containsPoint uses rectangle bounds", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    const obj = scene.spawn({
      type: "cube",
      id: "c1",
      position: { x: 0, y: 0 },
    });
    assert.equal(obj.containsPoint({ x: 10, y: 10 }), true);
    assert.equal(obj.containsPoint({ x: 200, y: 200 }), false);
  });

  it("rejects duplicate ids", () => {
    const scene = new Scene({
      root: createMockRoot(),
      createElement: createMockElement,
    });
    scene.spawn({ type: "cube", id: "c1" });
    assert.throws(() => scene.spawn({ type: "cube", id: "c1" }), /already exists/);
  });
});
