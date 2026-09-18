/**
 * Visible palm cursor on the scene root — shows where Jarvis maps the hand.
 */
export class HandPointer {
  /**
   * @param {object} root
   * @param {(tag: string) => object} [createElement]
   */
  constructor(root, createElement) {
    const create =
      createElement ||
      (typeof document !== "undefined"
        ? (tag) => document.createElement(tag)
        : null);
    if (!root || !create) {
      this.element = null;
      return;
    }
    this.element = create("div");
    this.element.className = "hand-pointer";
    this.element.setAttribute?.("aria-hidden", "true");
    if (typeof root.appendChild === "function") {
      root.appendChild(this.element);
    }
    /** @type {{ x: number, y: number } | null} */
    this.position = null;
  }

  /**
   * @param {{ x: number, y: number }} position
   * @param {{ hovering?: boolean, grabbing?: boolean }} [state]
   */
  setPosition(position, state = {}) {
    if (!this.element || !position) return;
    this.position = { x: position.x, y: position.y };
    const style = this.element.style;
    if (style) {
      style.transform = `translate(${position.x}px, ${position.y}px) translate(-50%, -50%)`;
    }
    this.element.classList?.add?.("is-visible");
    this.element.classList?.toggle?.("is-hovering", Boolean(state.hovering));
    this.element.classList?.toggle?.("is-grabbing", Boolean(state.grabbing));
  }

  hide() {
    this.position = null;
    this.element?.classList?.remove?.("is-visible", "is-hovering", "is-grabbing");
  }
}
