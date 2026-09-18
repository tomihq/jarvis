/**
 * Base scene object: model state + render() → DOM.
 * Neither Jarvis nor HandInput mutate the DOM directly.
 */

export class SceneObject {
  /**
   * @param {object} opts
   * @param {string} opts.id
   * @param {string} opts.type
   * @param {{ x: number, y: number }} [opts.position]
   * @param {boolean} [opts.interactive]
   * @param {object} [opts.metadata]
   * @param {number} [opts.width]
   * @param {number} [opts.height]
   * @param {(tag: string) => object} [opts.createElement]
   */
  constructor({
    id,
    type,
    position = { x: 0, y: 0 },
    interactive = true,
    metadata = {},
    width = 80,
    height = 80,
    createElement,
  }) {
    if (!id) throw new Error("SceneObject requires id");
    if (!type) throw new Error("SceneObject requires type");

    this.id = id;
    this.type = type;
    this.position = { x: position.x ?? 0, y: position.y ?? 0 };
    this.interactive = Boolean(interactive);
    this.metadata = { ...metadata };
    this.width = width;
    this.height = height;
    /** @type {boolean} hand pointer over this object */
    this.hovered = false;
    /** @type {boolean} currently grabbed */
    this.grabbed = false;
    this._createElement =
      createElement ||
      (typeof document !== "undefined"
        ? (tag) => document.createElement(tag)
        : null);
    /** @type {object | null} */
    this.element = null;
    /** @type {object | null} */
    this._root = null;
  }

  /**
   * Ensure DOM node exists and is attached under root.
   * @param {object} root
   */
  attach(root) {
    if (!this._createElement) {
      throw new Error("No createElement available; inject one for headless use");
    }
    if (!this.element) {
      this.element = this._createElement("div");
      this.element.className = `scene-object scene-object--${this.type}`;
      if (this.element.dataset) {
        this.element.dataset.id = this.id;
        this.element.dataset.type = this.type;
      }
      this.element.style = this.element.style || {};
      this.element.style.position = "absolute";
      this.element.style.width = `${this.width}px`;
      this.element.style.height = `${this.height}px`;
      this.element.style.boxSizing = "border-box";
    }
    this._root = root;
    if (typeof root.appendChild === "function" && this.element.parentNode !== root) {
      root.appendChild(this.element);
    }
    this.render();
  }

  /** Sync model → DOM. Safe no-op if not attached. */
  render() {
    if (!this.element || !this.element.style) return;
    const { x, y } = this.position;
    this.element.style.transform = `translate(${x}px, ${y}px)`;
    this.element.classList?.toggle?.("is-interactive", this.interactive);
    this.element.classList?.toggle?.("is-hovered", Boolean(this.hovered));
    this.element.classList?.toggle?.("is-grabbed", Boolean(this.grabbed));
    if (this.metadata.label != null && "textContent" in this.element) {
      this.element.textContent = String(this.metadata.label);
    }
  }

  /** Detach from DOM without clearing model state. */
  detach() {
    if (this.element && typeof this.element.remove === "function") {
      this.element.remove();
    } else if (this._root && this.element && typeof this._root.removeChild === "function") {
      try {
        this._root.removeChild(this.element);
      } catch (_) {
        /* already detached */
      }
    }
    this._root = null;
  }

  /**
   * Axis-aligned bounds in scene coordinates (top-left origin).
   * @returns {{ x: number, y: number, width: number, height: number }}
   */
  getBounds() {
    return {
      x: this.position.x,
      y: this.position.y,
      width: this.width,
      height: this.height,
    };
  }

  /**
   * @param {{ x: number, y: number }} point
   * @returns {boolean}
   */
  containsPoint(point) {
    const b = this.getBounds();
    return (
      point.x >= b.x &&
      point.x <= b.x + b.width &&
      point.y >= b.y &&
      point.y <= b.y + b.height
    );
  }
}
