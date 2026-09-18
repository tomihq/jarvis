import { describe, it, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { handleSceneEvent, initScene } from "./bootstrap.js";

function createMockElement(tag) {
  return {
    tagName: String(tag).toUpperCase(),
    className: "",
    dataset: {},
    style: {},
    textContent: "",
    parentNode: null,
    classList: { toggle() {} },
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    },
  };
}

function createMockRoot() {
  const children = [];
  const root = {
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
  return root;
}

describe("handleSceneEvent", () => {
  beforeEach(() => {
    const root = createMockRoot();
    // Patch document.createElement for browser-less init
    globalThis.document = {
      createElement: createMockElement,
      getElementById: () => root,
      readyState: "complete",
      addEventListener() {},
    };
    initScene(root);
  });

  it("spawn maps objectType → Scene descriptor.type", () => {
    const obj = handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "cube",
      id: "ws-cube-1",
      interactive: true,
      position: { x: 12, y: 34 },
    });
    assert.ok(obj);
    assert.equal(obj.id, "ws-cube-1");
    assert.equal(obj.type, "cube");
    assert.deepEqual(obj.position, { x: 12, y: 34 });
  });

  it("remove drops the object", () => {
    handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "cube",
      id: "ws-cube-2",
    });
    assert.equal(
      handleSceneEvent({ type: "scene", action: "remove", id: "ws-cube-2" }),
      true
    );
  });

  it("update merges metadata", () => {
    handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "cube",
      id: "ws-cube-3",
    });
    const obj = handleSceneEvent({
      type: "scene",
      action: "update",
      id: "ws-cube-3",
      metadata: { label: "BOX" },
      interactive: false,
    });
    assert.equal(obj.metadata.label, "BOX");
    assert.equal(obj.interactive, false);
  });
});
