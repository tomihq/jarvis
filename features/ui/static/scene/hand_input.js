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
 * @description Owner may still emit this; InteractionEngine ignores it for geometry.
 *
 * @typedef {object} ResizeStartEvent
 * @property {"resize.start"} type
 * @property {string} ownerHandId
 * @property {string} helperHandId
 * @property {Vec2} position
 *
 * @typedef {object} ResizeMoveEvent
 * @property {"resize.move"} type
 * @property {string} ownerHandId
 * @property {string} helperHandId
 * @property {Vec2} position
 * @property {Vec2} delta
 *
 * @typedef {object} ResizeEndEvent
 * @property {"resize.end"} type
 * @property {string} ownerHandId
 * @property {string} helperHandId
 *
 * @typedef {PinchEvent | HandMoveEvent | HandRotateEvent | ResizeStartEvent | ResizeMoveEvent | ResizeEndEvent} HandEvent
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
  RESIZE_START: "resize.start",
  RESIZE_MOVE: "resize.move",
  RESIZE_END: "resize.end",
});
