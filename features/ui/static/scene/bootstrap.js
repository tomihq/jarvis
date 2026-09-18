import { Scene } from "./scene.js";
import { FakeHandInput } from "./fake_hand_input.js";
import { InteractionEngine } from "./interaction_engine.js";

/**
 * Wire Scene + InteractionEngine + FakeHandInput for the HUD.
 * Exposes a small API on window.jarvisScene for app.js (non-module).
 */

let scene = null;
let handInput = null;
let engine = null;

export function initScene(rootEl) {
  const root = rootEl || document.getElementById("scene-root");
  if (!root) {
    console.warn("[scene] #scene-root missing");
    return null;
  }

  scene = new Scene({ root });
  handInput = new FakeHandInput();
  engine = new InteractionEngine({ handInput, scene });

  const api = {
    scene,
    handInput,
    engine,
    handleSceneEvent,
  };
  if (typeof window !== "undefined") {
    window.jarvisScene = api;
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
    const descriptor = {
      type: objectType,
      id: msg.id,
      interactive: msg.interactive !== false,
      position: msg.position,
      metadata: msg.metadata,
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

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => initScene());
  } else {
    initScene();
  }
}
