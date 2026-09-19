import { CubeObject } from "./objects/cube.js";
import { WidgetObject } from "./objects/widget.js";

/**
 * Registry of HUD figure types.
 * All product widgets share WidgetObject (one geometric figure).
 * cube remains for InteractionEngine / Scene unit tests only.
 */
const REGISTRY = {
  cube: CubeObject,
  widget: WidgetObject,
};

/**
 * @param {string} type
 * @param {typeof import('./scene_object.js').SceneObject} ctor
 */
export function registerObjectType(type, ctor) {
  REGISTRY[type] = ctor;
}

/**
 * @param {object} descriptor
 * @param {string} descriptor.type
 * @param {string} descriptor.id
 * @returns {import('./scene_object.js').SceneObject}
 */
export function createObject(descriptor) {
  if (!descriptor || !descriptor.type) {
    throw new Error("descriptor.type is required");
  }
  const Ctor = REGISTRY[descriptor.type];
  if (!Ctor) {
    throw new Error(`Unknown scene object type: ${descriptor.type}`);
  }
  return new Ctor(descriptor);
}

export function knownTypes() {
  return Object.keys(REGISTRY);
}
