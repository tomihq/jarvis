import { Scene } from "./scene.js";
import { FakeHandInput } from "./fake_hand_input.js";
import { InteractionEngine } from "./interaction_engine.js";
import { HandGestureClient } from "../hand/hand_gesture_client.js";
import { HandPointer } from "./hand_pointer.js";

/**
 * Wire Scene + InteractionEngine + FakeHandInput + HandGestureClient for the HUD.
 * Exposes a small API on window.jarvisScene for app.js (non-module).
 */

let scene = null;
let handInput = null;
let engine = null;
let gestureClient = null;
let handPointer = null;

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

  scene = new Scene({ root });
  handInput = new FakeHandInput();
  handPointer = new HandPointer(root);
  engine = new InteractionEngine({
    handInput,
    scene,
    pointer: handPointer,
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
    handPointer,
    handleSceneEvent,
    adoptSceneWidgets: () => adoptSceneWidgets(scene, root),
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

  console.warn("[scene] unknown action:", action);
  return null;
}

/**
 * Promote HUD panels marked `[data-scene-widget]` into Scene figures so the
 * InteractionEngine can grab / move / scale them. Panels keep their own CSS;
 * only geometry (position + width) is driven by the figure model.
 *
 * @param {import('./scene.js').Scene} scene
 * @param {object} root
 */
export function adoptSceneWidgets(scene, root) {
  if (!scene || !root) return [];
  if (typeof document === "undefined" || typeof document.querySelectorAll !== "function") {
    return [];
  }

  const adopted = [];
  const nodes = document.querySelectorAll("[data-scene-widget]");
  for (const el of nodes) {
    const kind =
      String(el.getAttribute("data-scene-widget") || "widget").trim() || "widget";
    const id = el.id || `widget-${kind}`;
    if (scene.get(id)) continue;

    const rootRect =
      typeof root.getBoundingClientRect === "function"
        ? root.getBoundingClientRect()
        : { left: 0, top: 0 };
    const rect =
      typeof el.getBoundingClientRect === "function"
        ? el.getBoundingClientRect()
        : { left: 0, top: 0, width: 220, height: 160 };

    const width = Math.max(1, rect.width || el.offsetWidth || 220);
    const height = Math.max(1, rect.height || el.offsetHeight || 160);
    const position = {
      x: Math.max(0, (rect.left || 0) - (rootRect.left || 0)),
      y: Math.max(0, (rect.top || 0) - (rootRect.top || 0)),
    };

    try {
      const obj = scene.spawn({
        type: "widget",
        id,
        interactive: true,
        position,
        width,
        height,
        metadata: { kind },
        hostElement: el,
      });
      adopted.push(obj);
    } catch (err) {
      console.warn("[scene] adopt widget failed:", err?.message || err);
    }
  }
  return adopted;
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
