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

  const api = {
    scene,
    handInput,
    engine,
    gestureClient,
    handPointer,
    handleSceneEvent,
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
    const width = 140;
    const height = 140;
    let position = msg.position;
    if (!position || typeof position.x !== "number" || typeof position.y !== "number") {
      position = centerInRoot(scene._root, width, height);
    }
    const rawType = String(objectType).toLowerCase();
    const isRectAlias = rawType === "rectangle" || rawType === "rect";
    const descriptor = {
      type: isRectAlias ? "cube" : objectType,
      id: msg.id,
      interactive: msg.interactive !== false,
      position,
      metadata: {
        ...(isRectAlias ? { label: "rectangle" } : {}),
        ...(msg.metadata || {}),
      },
      width,
      height,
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
