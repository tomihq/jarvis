import { createObject } from "./object_factory.js";

/**
 * HUD scene: source of truth for visual figures.
 * Jarvis: spawn / remove / update metadata.
 * Hand interaction mutates geometry (position / size) via InteractionEngine.
 */
export class Scene {
  /**
   * @param {object} [opts]
   * @param {object} [opts.root] - DOM (or mock) container for objects
   * @param {(tag: string) => object} [opts.createElement]
   */
  constructor({ root = null, createElement } = {}) {
    this._root = root;
    this._createElement = createElement;
    /** @type {Map<string, import('./scene_object.js').SceneObject>} */
    this._objects = new Map();
  }

  setRoot(root) {
    this._root = root;
    for (const obj of this._objects.values()) {
      obj.attach(root);
    }
  }

  /**
   * @param {object} descriptor
   * @param {string} descriptor.type
   * @param {string} [descriptor.id]
   * @param {boolean} [descriptor.interactive]
   * @param {{ x: number, y: number }} [descriptor.position]
   * @param {object} [descriptor.metadata]
   */
  spawn(descriptor) {
    if (!descriptor || !descriptor.type) {
      throw new Error("spawn requires descriptor.type");
    }
    const id = descriptor.id || `${descriptor.type}-${cryptoRandomId()}`;
    if (this._objects.has(id)) {
      throw new Error(`Object already exists: ${id}`);
    }
    const obj = createObject({
      ...descriptor,
      id,
      createElement: descriptor.createElement || this._createElement,
    });
    this._objects.set(id, obj);
    this.bringToFront(id);
    if (this._root) {
      obj.attach(this._root);
    } else {
      obj.render();
    }
    return obj;
  }

  /**
   * Raise an object above every other figure (paint + hit-test).
   * @param {string} id
   * @returns {import('./scene_object.js').SceneObject | null}
   */
  bringToFront(id) {
    const obj = this._objects.get(id);
    if (!obj) return null;
    let maxZ = 20;
    for (const other of this._objects.values()) {
      if (other === obj) continue;
      const z = Number(other.zIndex) || 0;
      if (z > maxZ) maxZ = z;
    }
    obj.zIndex = maxZ + 1;
    obj.render();
    return obj;
  }

  /**
   * @param {string} id
   * @returns {boolean}
   */
  remove(id) {
    const obj = this._objects.get(id);
    if (!obj) return false;
    obj.detach();
    this._objects.delete(id);
    return true;
  }

  /**
   * Update metadata / interactive flag only (Jarvis ownership).
   * Position changes belong to InteractionEngine via grab/move.
   * @param {string} id
   * @param {object} patch
   */
  update(id, patch = {}) {
    const obj = this._objects.get(id);
    if (!obj) {
      throw new Error(`Unknown object: ${id}`);
    }
    if (patch.metadata && typeof patch.metadata === "object") {
      obj.metadata = { ...obj.metadata, ...patch.metadata };
    }
    if (typeof patch.interactive === "boolean") {
      obj.interactive = patch.interactive;
    }
    obj.render();
    return obj;
  }

  /**
   * @param {string} id
   */
  get(id) {
    return this._objects.get(id) || null;
  }

  /** @returns {import('./scene_object.js').SceneObject[]} */
  interactiveObjects() {
    return [...this._objects.values()].filter((o) => o.interactive);
  }

  /** @returns {import('./scene_object.js').SceneObject[]} */
  all() {
    return [...this._objects.values()];
  }
}

function cryptoRandomId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `obj-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}
