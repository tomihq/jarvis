const STALE_MS = 400;

/**
 * Normalize producer hand ids to a stable Left | Right key.
 * @param {string} handId
 * @returns {"Left" | "Right" | null}
 */
export function normalizeHandId(handId) {
  const s = String(handId || "").toLowerCase();
  if (s.includes("left")) return "Left";
  if (s.includes("right")) return "Right";
  return null;
}

/**
 * At most two cursors (Left / Right). Removes stale ghosts.
 */
export class HandPointers {
  /**
   * @param {object} root
   * @param {(tag: string) => object} [createElement]
   */
  constructor(root, createElement) {
    this._create =
      createElement ||
      (typeof document !== "undefined"
        ? (tag) => document.createElement(tag)
        : null);
    this._root = root && this._create ? root : null;
    /** @type {Map<string, { el: object, position: { x: number, y: number } | null, timer: ReturnType<typeof setTimeout> | null }>} */
    this._hands = new Map();

    // Drop leftover .hand-pointer nodes from prior inits / HMR.
    this._scrubDom();
  }

  /**
   * @param {string} handId
   * @param {{ x: number, y: number }} position
   * @param {{ hovering?: boolean, grabbing?: boolean, resizing?: boolean, edgeAssist?: boolean }} [state]
   */
  setPosition(handId, position, state = {}) {
    const id = normalizeHandId(handId);
    if (!this._root || !id || !position) return;
    if (!Number.isFinite(position.x) || !Number.isFinite(position.y)) return;

    const entry = this._ensure(id);
    entry.position = { x: position.x, y: position.y };
    const { el } = entry;
    if (el.style) {
      el.style.transform = `translate(${position.x}px, ${position.y}px) translate(-50%, -50%)`;
    }
    el.classList?.add?.("is-visible");
    el.classList?.toggle?.("is-hovering", Boolean(state.hovering));
    el.classList?.toggle?.("is-grabbing", Boolean(state.grabbing));
    el.classList?.toggle?.("is-resizing", Boolean(state.resizing));
    el.classList?.toggle?.("is-edge-assist", Boolean(state.edgeAssist));

    if (entry.timer) clearTimeout(entry.timer);
    entry.timer = setTimeout(() => this.hide(id), STALE_MS);
  }

  /**
   * @param {string} [handId] omit to hide all
   */
  hide(handId) {
    if (handId) {
      const id = normalizeHandId(handId) || handId;
      const entry = this._hands.get(id);
      if (!entry) return;
      if (entry.timer) {
        clearTimeout(entry.timer);
        entry.timer = null;
      }
      entry.position = null;
      entry.el.classList?.remove?.(
        "is-visible",
        "is-hovering",
        "is-grabbing",
        "is-resizing",
        "is-edge-assist"
      );
      return;
    }
    for (const id of [...this._hands.keys()]) {
      this.hide(id);
    }
  }

  /** Remove cursor nodes from DOM (call on dispose / re-init). */
  destroy() {
    this.hide();
    for (const entry of this._hands.values()) {
      if (entry.timer) clearTimeout(entry.timer);
      entry.el.remove?.();
    }
    this._hands.clear();
    this._scrubDom();
  }

  _scrubDom() {
    if (!this._root?.querySelectorAll) return;
    for (const node of [...this._root.querySelectorAll(".hand-pointer")]) {
      node.remove?.();
    }
  }

  /**
   * @param {"Left" | "Right"} handId
   */
  _ensure(handId) {
    let entry = this._hands.get(handId);
    if (entry) return entry;

    const el = this._create("div");
    const side = handId === "Left" ? "left" : "right";
    el.className = `hand-pointer hand-pointer--${side}`;
    el.dataset.handId = handId;
    el.setAttribute?.("aria-hidden", "true");
    this._root.appendChild?.(el);
    entry = { el, position: null, timer: null };
    this._hands.set(handId, entry);
    return entry;
  }
}

/** @deprecated use HandPointers */
export const HandPointer = HandPointers;
