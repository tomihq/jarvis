/**
 * Hand input contract (2D events only).
 *
 * Projection from 3D hand tracking → 2D HandEvent belongs in the external
 * hand-geometry adapter, not in the HUD.
 *
 * @typedef {{ x: number, y: number }} Vec2
 *
 * @typedef {object} PinchEvent
 * @property {"pinch.start" | "pinch.end"} type
 * @property {string} handId
 * @property {Vec2} position
 *
 * @typedef {object} HandMoveEvent
 * @property {"hand.move"} type
 * @property {string} handId
 * @property {Vec2} position
 * @property {Vec2} delta
 *
 * @typedef {object} HandRotateEvent
 * @property {"hand.rotate"} type
 * @property {string} handId
 * @property {number} deltaRotation
 * @description Reserved for post-MVP; InteractionEngine ignores this for now.
 *
 * @typedef {PinchEvent | HandMoveEvent | HandRotateEvent} HandEvent
 *
 * @typedef {() => void} Unsubscribe
 *
 * @typedef {object} HandInput
 * @property {(callback: (event: HandEvent) => void) => Unsubscribe} onEvent
 */

export const HAND_EVENT_TYPES = Object.freeze({
  PINCH_START: "pinch.start",
  PINCH_END: "pinch.end",
  MOVE: "hand.move",
  ROTATE: "hand.rotate",
});
