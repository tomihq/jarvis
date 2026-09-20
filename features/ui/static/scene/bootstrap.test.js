import { describe, it, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { handleSceneEvent, initScene } from "./bootstrap.js";
import { LAYOUT_STORAGE_KEY } from "./layout.js";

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

function createMockRoot(size = {}) {
  const children = [];
  const root = {
    children,
    clientWidth: size.width ?? 1000,
    clientHeight: size.height ?? 800,
    offsetWidth: size.width ?? 1000,
    offsetHeight: size.height ?? 800,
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

  it("reset_layout restores widgets to column plan", () => {
    const root = createMockRoot({ width: 1000, height: 800 });
    globalThis.document = {
      createElement: createMockElement,
      getElementById: () => root,
      readyState: "complete",
      addEventListener() {},
      querySelectorAll: () => [],
    };
    globalThis.localStorage = {
      store: {},
      getItem(k) {
        return this.store[k] ?? null;
      },
      setItem(k, v) {
        this.store[k] = String(v);
      },
      removeItem(k) {
        delete this.store[k];
      },
    };
    const api = initScene(root);
    const left = handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "widget",
      id: "w-left",
      position: { x: 400, y: 400 },
      width: 400,
      height: 300,
      metadata: { column: "left" },
    });
    const right = handleSceneEvent({
      type: "scene",
      action: "spawn",
      objectType: "widget",
      id: "w-right",
      position: { x: 10, y: 10 },
      width: 400,
      height: 300,
      metadata: { column: "right" },
    });
    // Simulate content floor used by real adopt.
    left.minWidth = 240;
    left.minHeight = 160;
    right.minWidth = 240;
    right.minHeight = 160;

    const updated = handleSceneEvent({
      type: "scene",
      action: "reset_layout",
    });
    assert.ok(Array.isArray(updated));
    assert.equal(updated.length, 2);
    assert.equal(left.width, 240);
    assert.equal(left.height, 160);
    // Column padX is 24, but clamp uses VIEWPORT_INSET (48).
    assert.equal(left.position.x, 48);
    assert.equal(left.position.y, 96);
    assert.equal(right.width, 240);
    assert.equal(right.height, 160);
    assert.ok(right.position.x > 500);
    assert.equal(right.position.y, 96);
    assert.ok(globalThis.localStorage.getItem(LAYOUT_STORAGE_KEY));
    api.gestureClient.disconnect();
  });
});
