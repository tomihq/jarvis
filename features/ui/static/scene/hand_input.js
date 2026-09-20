/**
 * Hand input contract (2D events only).
 *
 * Aligned to hand_gesture wire protocol:
 *   hand.move              → free palm (hover / cursor)
 *   pinch.start|move|end   → thumb–index (create / stretch / helper-resize)
 *   grab.start|move|end    → fist (select + move figure)
 *
 * Bimanual resize is derived by the consumer (1st hand pinch OR fist =
 * owner; 2nd pinch while owner holds = helper). No resize.* on the wire.
 *
 * Projection from 3D hand tracking → 2D HandEvent belongs in the external
 * hand-geometry adapter / HandGestureClient, not in the HUD.
 *
 * @typedef {{ x: number, y: number }} Vec2
 *
 * @typedef {object} PinchEvent
 * @property {"pinch.start" | "pinch.move" | "pinch.end"} type
 * @property {string} handId
 * @property {Vec2} position
 * @property {Vec2} [delta] present on pinch.move
 *
 * @typedef {object} GrabEvent
 * @property {"grab.start" | "grab.move" | "grab.end"} type
 * @property {string} handId
 * @property {Vec2} position
 * @property {Vec2} [delta] present on grab.move
 *
 * @typedef {object} HandMoveEvent
 * @property {"hand.move"} type
 * @property {string} handId
 * @property {Vec2} position
 * @property {Vec2} delta
 *
 * @typedef {PinchEvent | GrabEvent | HandMoveEvent} HandEvent
 *
 * @typedef {() => void} Unsubscribe
 *
 * @typedef {object} HandInput
 * @property {(callback: (event: HandEvent) => void) => Unsubscribe} onEvent
 */

export const HAND_EVENT_TYPES = Object.freeze({
  PINCH_START: "pinch.start",
  PINCH_MOVE: "pinch.move",
  PINCH_END: "pinch.end",
  GRAB_START: "grab.start",
  GRAB_MOVE: "grab.move",
  GRAB_END: "grab.end",
  MOVE: "hand.move",
});
