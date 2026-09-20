import { Scene } from "./scene.js";
import { FakeHandInput } from "./fake_hand_input.js";
import { InteractionEngine } from "./interaction_engine.js";
import { HandGestureClient } from "../hand/hand_gesture_client.js";
import { HandPointers } from "./hand_pointer.js";
import {
  clampPosition,
  clearSavedLayout,
  loadSavedLayout,
  planColumnLayout,
  saveSceneLayout,
} from "./layout.js";
import { VIEWPORT_INSET } from "./interaction_engine.js";

/**
 * Wire Scene + InteractionEngine + FakeHandInput + HandGestureClient for the HUD.
 * Exposes a small API on window.jarvisScene for app.js (non-module).
 */

let scene = null;
let handInput = null;
let engine = null;
let gestureClient = null;
let handPointers = null;

export function initScene(rootEl) {
  const root = rootEl || document.getElementById("scene-root");
  if (!root) {
    console.warn("[scene] #scene-root missing");
    return null;
  }

  if (gestureClient) {
    gestureClient.disconnect();
    gestureClient = null;
  }
  if (engine) {
    engine.dispose();
    engine = null;
  }
  if (handPointers) {
    handPointers.destroy();
    handPointers = null;
  }

  scene = new Scene({ root });
  handInput = new FakeHandInput();
  handPointers = new HandPointers(root);
  root.classList?.remove?.("is-debug-hands");
  engine = new InteractionEngine({
    handInput,
    scene,
    pointers: handPointers,
  });
  gestureClient = new HandGestureClient({
    handInput,
    getViewport: () => {
      const w = root.clientWidth || root.offsetWidth || 0;
      const h = root.clientHeight || root.offsetHeight || 0;
      if (!(w > 0) || !(h > 0)) {
        if (typeof window !== "undefined") {
          return { width: window.innerWidth, height: window.innerHeight };
        }
        return null;
      }
      return { width: w, height: h };
    },
  });
  gestureClient.connect();

  scheduleAdoptWidgets(scene, root);

  const api = {
    scene,
    handInput,
    engine,
    gestureClient,
    handPointers,
    handleSceneEvent,
    adoptSceneWidgets: () => adoptSceneWidgets(scene, root),
    resetSceneLayout: () => resetSceneLayout(scene, root),
  };
  if (typeof window !== "undefined") {
    window.jarvisScene = api;
    window.addEventListener(
      "beforeunload",
      () => {
        if (gestureClient) gestureClient.disconnect();
      },
      { once: true }
    );
  }
  return api;
}

/**
 * WebSocket envelope → Scene actions.
 * Envelope: { type: "scene", action, ...descriptor fields }
 * Descriptor type uses `objectType` on the wire to avoid clashing with envelope.type.
 *
 * @param {object} msg
 */
export function handleSceneEvent(msg) {
  if (!scene) {
    console.warn("[scene] not initialized");
    return null;
  }
  if (!msg || msg.type !== "scene") {
    return null;
  }

  const action = msg.action;
  if (action === "spawn") {
    const objectType = msg.objectType || msg.object_type;
    if (!objectType) {
      console.warn("[scene] spawn requires objectType");
      return null;
    }
    const width =
      typeof msg.width === "number" ? msg.width : undefined;
    const height =
      typeof msg.height === "number" ? msg.height : undefined;
    let position = msg.position;
    if (!position || typeof position.x !== "number" || typeof position.y !== "number") {
      // Fallback size for centering before the object ctor applies defaults.
      const cw = width ?? 140;
      const ch = height ?? 140;
      position = centerInRoot(scene._root, cw, ch);
    }
    const descriptor = {
      type: objectType,
      id: msg.id,
      interactive: msg.interactive !== false,
      position,
      metadata: msg.metadata || {},
      ...(width != null ? { width } : {}),
      ...(height != null ? { height } : {}),
    };
    try {
      return scene.spawn(descriptor);
    } catch (err) {
      console.warn("[scene] spawn failed:", err.message || err);
      return null;
    }
  }

  if (action === "remove") {
    if (!msg.id) {
      console.warn("[scene] remove requires id");
      return false;
    }
    return scene.remove(msg.id);
  }

  if (action === "update") {
    if (!msg.id) {
      console.warn("[scene] update requires id");
      return null;
    }
    try {
      return scene.update(msg.id, {
        metadata: msg.metadata,
        interactive: msg.interactive,
      });
    } catch (err) {
      console.warn("[scene] update failed:", err.message || err);
      return null;
    }
  }

  if (action === "reset_layout") {
    const root = scene._root;
    return resetSceneLayout(scene, root);
  }

  console.warn("[scene] unknown action:", action);
  return null;
}

/**
 * Promote HUD panels marked `[data-scene-widget]` into Scene figures.
 *
 * 1. Measure all panels while still in document flow (avoids cascade overlap).
 * 2. Place with a deterministic left/right column plan (never stacked on load).
 * 3. Prefer last free-drag positions from localStorage when present.
 *
 * @param {import('./scene.js').Scene} scene
 * @param {object} root
 */
export function adoptSceneWidgets(scene, root) {
  if (!scene || !root) return [];
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") {
    return [];
  }

  const nodes = [...document.querySelectorAll("[data-scene-widget]")];
  if (!nodes.length) return [];

  const rootW =
    root.clientWidth ||
    root.offsetWidth ||
    (typeof window !== "undefined" ? window.innerWidth : 800);
  const rootH =
    root.clientHeight ||
    root.offsetHeight ||
    (typeof window !== "undefined" ? window.innerHeight : 600);

  // Phase 1 — measure everything before any reparent.
  const measured = [];
  for (const el of nodes) {
    const kind =
      String(el.getAttribute("data-scene-widget") || "widget").trim() || "widget";
    const id = el.id || `widget-${kind}`;
    if (scene.get(id)) continue;
    const columnAttr = String(el.getAttribute("data-scene-column") || "").toLowerCase();
    const column = columnAttr === "right" ? "right" : "left";
    const width = Math.max(
      1,
      el.offsetWidth ||
        (typeof el.getBoundingClientRect === "function"
          ? el.getBoundingClientRect().width
          : 0) ||
        280
    );
    const height = Math.max(
      1,
      el.offsetHeight ||
        (typeof el.getBoundingClientRect === "function"
          ? el.getBoundingClientRect().height
          : 0) ||
        120
    );
    measured.push({ el, id, kind, column, width, height });
  }

  const planned = planColumnLayout(
    measured.map(({ id, column, width, height }) => ({
      id,
      column,
      width,
      height,
    })),
    { rootWidth: rootW, rootHeight: rootH }
  );
  const saved = loadSavedLayout();

  const adopted = [];
  for (const item of measured) {
    const slot = planned.get(item.id) || {
      x: 24,
      y: 96,
      width: item.width,
      height: item.height,
    };
    const fromSave = saved[item.id];
    // Content size measured in-flow = floor; saved size may grow but not shrink past it.
    const minWidth = item.width;
    const minHeight = item.height;
    const width = Math.max(
      minWidth,
      fromSave?.width > 0 ? fromSave.width : item.width
    );
    const height = Math.max(
      minHeight,
      fromSave?.height > 0 ? fromSave.height : item.height
    );
    const rawPos = fromSave
      ? { x: fromSave.x, y: fromSave.y }
      : { x: slot.x, y: slot.y };
    const position = clampPosition(
      rawPos,
      { width, height },
      { width: rootW, height: rootH },
      { margin: VIEWPORT_INSET }
    );

    try {
      const obj = scene.spawn({
        type: "widget",
        id: item.id,
        interactive: true,
        position,
        width,
        height,
        minWidth,
        minHeight,
        metadata: { kind: item.kind, column: item.column },
        hostElement: item.el,
      });
      const persist = () => saveSceneLayout(scene);
      obj.onRelease = persist;
      obj.onScale = persist;
      adopted.push(obj);
    } catch (err) {
      console.warn("[scene] adopt widget failed:", err?.message || err);
    }
  }
  return adopted;
}

/**
 * Restore widgets to the cold-start column plan (natural size + stacked
 * left/right). Clears persisted free-drag geometry.
 *
 * @param {import('./scene.js').Scene} scene
 * @param {object} root
 * @returns {import('./scene_object.js').SceneObject[]}
 */
export function resetSceneLayout(scene, root) {
  if (!scene) return [];
  clearSavedLayout();

  const widgets = scene.all().filter((o) => o.type === "widget");
  if (!widgets.length) return [];

  const rootW =
    (root && (root.clientWidth || root.offsetWidth)) ||
    (typeof window !== "undefined" ? window.innerWidth : 800);
  const rootH =
    (root && (root.clientHeight || root.offsetHeight)) ||
    (typeof window !== "undefined" ? window.innerHeight : 600);

  const items = widgets.map((w) => {
    const column = w.metadata?.column === "right" ? "right" : "left";
    const width = Math.max(
      1,
      Number(w.minWidth) > 0 ? Number(w.minWidth) : w.width || 280
    );
    const height = Math.max(
      1,
      Number(w.minHeight) > 0 ? Number(w.minHeight) : w.height || 120
    );
    return { id: w.id, column, width, height };
  });

  const planned = planColumnLayout(items, {
    rootWidth: rootW,
    rootHeight: rootH,
  });

  const updated = [];
  for (const w of widgets) {
    const slot = planned.get(w.id);
    if (!slot) continue;
    w.width = slot.width;
    w.height = slot.height;
    w.position = clampPosition(
      { x: slot.x, y: slot.y },
      { width: w.width, height: w.height },
      { width: rootW, height: rootH },
      { margin: VIEWPORT_INSET }
    );
    w.grabbed = false;
    w.hovered = false;
    w.activeCorner = null;
    w.render();
    updated.push(w);
  }

  saveSceneLayout(scene);
  return updated;
}

/** Wait for layout before measuring panel boxes. */
function scheduleAdoptWidgets(scene, root) {
  const run = () => adoptSceneWidgets(scene, root);
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => requestAnimationFrame(run));
  } else {
    run();
  }
}

/**
 * Top-left position so a box of width×height sits in the middle of root.
 * @param {object | null} root
 * @param {number} width
 * @param {number} height
 */
function centerInRoot(root, width, height) {
  const rw =
    (root && (root.clientWidth || root.offsetWidth)) ||
    (typeof window !== "undefined" ? window.innerWidth : 800);
  const rh =
    (root && (root.clientHeight || root.offsetHeight)) ||
    (typeof window !== "undefined" ? window.innerHeight : 600);
  return {
    x: Math.max(0, (rw - width) / 2),
    y: Math.max(0, (rh - height) / 2),
  };
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => initScene());
  } else {
    initScene();
  }
}
