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
  /** @type {{ gestureClient?: { disconnect: () => void } } | null} */
  let lastApi = null;

  beforeEach(() => {
    if (lastApi?.gestureClient) {
      lastApi.gestureClient.disconnect();
      lastApi = null;
    }
    const root = createMockRoot();
    // Patch document.createElement for browser-less init
    globalThis.document = {
      createElement: createMockElement,
      getElementById: () => root,
      readyState: "complete",
      addEventListener() {},
    };
    lastApi = initScene(root);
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

  it("spawn widget creates a mutable geometric figure", () => {
    const obj = handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "widget",
      id: "ws-widget-1",
      interactive: true,
      position: { x: 40, y: 50 },
      width: 200,
      height: 120,
      metadata: { kind: "spotify" },
    });
    assert.ok(obj);
    assert.equal(obj.type, "widget");
    assert.equal(obj.metadata.kind, "spotify");
    assert.equal(obj.width, 200);
    assert.equal(obj.height, 120);
    assert.equal(typeof obj.scaleBy, "function");
    assert.equal(typeof obj.containsPoint, "function");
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

  it("centers spawn when position is omitted", () => {
    const root = createMockRoot();
    root.clientWidth = 1000;
    root.clientHeight = 800;
    globalThis.document = {
      createElement: createMockElement,
      getElementById: () => root,
      readyState: "complete",
      addEventListener() {},
    };
    const api = initScene(root);
    const obj = handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "cube",
      id: "centered-1",
      width: 140,
      height: 140,
    });
    assert.ok(obj);
    // 140×140 → (1000-140)/2 , (800-140)/2
    assert.deepEqual(obj.position, { x: 430, y: 330 });
    api.gestureClient.disconnect();
  });
});
