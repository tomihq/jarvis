import { describe, it, beforeEach } from "node:test";
import assert from "node:assert/strict";
import {
  LAYOUT_STORAGE_KEY,
  planColumnLayout,
  loadSavedLayout,
  saveSceneLayout,
  clearSavedLayout,
  clampPosition,
} from "./layout.js";

describe("planColumnLayout", () => {
  it("stacks left and right columns without overlap", () => {
    const plan = planColumnLayout(
      [
        { id: "a", column: "left", width: 200, height: 100 },
        { id: "b", column: "left", width: 200, height: 80 },
        { id: "c", column: "right", width: 220, height: 90 },
        { id: "d", column: "right", width: 220, height: 70 },
      ],
      { rootWidth: 1000, padX: 20, padY: 40, gap: 10 }
    );

    const a = plan.get("a");
    const b = plan.get("b");
    const c = plan.get("c");
    const d = plan.get("d");
    assert.equal(a.x, 20);
    assert.equal(a.y, 40);
    assert.equal(b.x, 20);
    assert.equal(b.y, 40 + 100 + 10);
    assert.equal(c.x, 1000 - 20 - 220);
    assert.equal(c.y, 40);
    assert.equal(d.y, 40 + 90 + 10);
    // left stack does not overlap itself
    assert.ok(b.y >= a.y + a.height);
    assert.ok(d.y >= c.y + c.height);
  });

  it("is deterministic for the same inputs", () => {
    const items = [
      { id: "spotify", column: "left", width: 260, height: 140 },
      { id: "radar", column: "right", width: 260, height: 160 },
    ];
    const opts = { rootWidth: 1280 };
    assert.deepEqual(
      [...planColumnLayout(items, opts).entries()],
      [...planColumnLayout(items, opts).entries()]
    );
  });
});

describe("layout persistence", () => {
  /** @type {{ store: Record<string, string>, getItem: Function, setItem: Function, removeItem: Function }} */
  let memory;

  beforeEach(() => {
    memory = {
      store: {},
      getItem(key) {
        return this.store[key] ?? null;
      },
      setItem(key, value) {
        this.store[key] = String(value);
      },
      removeItem(key) {
        delete this.store[key];
      },
    };
  });

  it("round-trips widget geometry", () => {
    const scene = {
      all: () => [
        {
          type: "widget",
          id: "widget-spotify",
          position: { x: 12, y: 34 },
          width: 200,
          height: 100,
        },
      ],
    };
    saveSceneLayout(scene, memory);
    const loaded = loadSavedLayout(memory);
    assert.deepEqual(loaded["widget-spotify"], {
      x: 12,
      y: 34,
      width: 200,
      height: 100,
    });
    assert.ok(memory.store[LAYOUT_STORAGE_KEY]);
  });

  it("clearSavedLayout removes persisted geometry", () => {
    memory.setItem(LAYOUT_STORAGE_KEY, JSON.stringify({ a: { x: 1, y: 2 } }));
    clearSavedLayout(memory);
    assert.equal(memory.getItem(LAYOUT_STORAGE_KEY), null);
  });

  it("clampPosition keeps boxes inside the root", () => {
    assert.deepEqual(
      clampPosition({ x: -40, y: 900 }, { width: 100, height: 50 }, {
        width: 400,
        height: 300,
      }),
      { x: 0, y: 250 }
    );
  });

  it("clampPosition inset margin keeps boxes off the edges", () => {
    assert.deepEqual(
      clampPosition(
        { x: 0, y: 0 },
        { width: 100, height: 50 },
        { width: 400, height: 300 },
        { margin: 40 }
      ),
      { x: 40, y: 40 }
    );
    assert.deepEqual(
      clampPosition(
        { x: 999, y: 999 },
        { width: 100, height: 50 },
        { width: 400, height: 300 },
        { margin: 40 }
      ),
      { x: 260, y: 210 }
    );
  });
});
