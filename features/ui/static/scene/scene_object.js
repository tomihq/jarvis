/**
 * Unique mutable geometric figure for the HUD scene.
 *
 * Content (spotify, weather, pepe, …) does not matter: InteractionEngine only
 * mutates geometry (position / size). Neither Jarvis nor HandInput touch the DOM
 * directly — they change this model and call render().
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
    this.element.style.position = "absolute";
    this.element.style.left = "0";
    this.element.style.top = "0";
    this.element.style.width = `${this.width}px`;
    this.element.style.height = `${this.height}px`;
    this.element.style.boxSizing = "border-box";
    this.element.style.transform = `translate(${x}px, ${y}px)`;
    this.element.classList?.toggle?.("is-interactive", this.interactive);
    this.element.classList?.toggle?.("is-hovered", Boolean(this.hovered));
    this.element.classList?.toggle?.("is-grabbed", Boolean(this.grabbed));
    // Only paint a label when the box has no rich children (plain figures).
    const childCount = this.element.childElementCount;
    if (
      this.metadata.label != null &&
      "textContent" in this.element &&
      !(typeof childCount === "number" && childCount > 0)
    ) {
      this.element.textContent = String(this.metadata.label);
    }
  }

  /**
   * Uniform scale about the figure center. Keeps hit-test bounds in sync.
   * @param {number} factor
   * @param {{ min?: number, max?: number }} [limits]
   */
  scaleBy(factor, limits = {}) {
    if (!(factor > 0) || !Number.isFinite(factor)) return;
    const min = limits.min ?? 48;
    const max = limits.max ?? 900;
    const cx = this.position.x + this.width / 2;
    const cy = this.position.y + this.height / 2;
    const nextW = clamp(this.width * factor, min, max);
    const nextH = clamp(this.height * factor, min, max);
    this.width = nextW;
    this.height = nextH;
    this.position = {
      x: cx - nextW / 2,
      y: cy - nextH / 2,
    };
  }

  /**
   * Corner-follow resize: move `corner` to `point`, keep the opposite corner fixed.
   * @param {"tl"|"tr"|"bl"|"br"} corner
   * @param {{ x: number, y: number }} point
   * @param {{ min?: number, max?: number }} [limits]
   */
  resizeFromCorner(corner, point, limits = {}) {
    if (!point || typeof point.x !== "number" || typeof point.y !== "number") {
      return;
    }
    const min = limits.min ?? 48;
    const max = limits.max ?? 900;
    const b = this.getBounds();
    let left = b.x;
    let top = b.y;
    let right = b.x + b.width;
    let bottom = b.y + b.height;

    switch (corner) {
      case "tl":
        left = point.x;
        top = point.y;
        break;
      case "tr":
        right = point.x;
        top = point.y;
        break;
      case "bl":
        left = point.x;
        bottom = point.y;
        break;
      case "br":
        right = point.x;
        bottom = point.y;
        break;
      default:
        return;
    }

    if (right - left < min) {
      if (corner === "tl" || corner === "bl") left = right - min;
      else right = left + min;
    }
    if (bottom - top < min) {
      if (corner === "tl" || corner === "tr") top = bottom - min;
      else bottom = top + min;
    }
    if (right - left > max) {
      if (corner === "tl" || corner === "bl") left = right - max;
      else right = left + max;
    }
    if (bottom - top > max) {
      if (corner === "tl" || corner === "tr") top = bottom - max;
      else bottom = top + max;
    }

    this.position = { x: left, y: top };
    this.width = right - left;
    this.height = bottom - top;
  }

  /**
   * Nearest corner id to a point (for helper latch).
   * @param {{ x: number, y: number }} point
   * @returns {"tl"|"tr"|"bl"|"br"}
   */
  nearestCorner(point) {
    const b = this.getBounds();
    const corners = {
      tl: { x: b.x, y: b.y },
      tr: { x: b.x + b.width, y: b.y },
      bl: { x: b.x, y: b.y + b.height },
      br: { x: b.x + b.width, y: b.y + b.height },
    };
    let best = "br";
    let bestDist = Infinity;
    for (const [id, c] of Object.entries(corners)) {
      const dx = c.x - point.x;
      const dy = c.y - point.y;
      const d = dx * dx + dy * dy;
      if (d < bestDist) {
        bestDist = d;
        best = /** @type {"tl"|"tr"|"bl"|"br"} */ (id);
      }
    }
    return best;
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

/**
 * @param {number} value
 * @param {number} min
 * @param {number} max
 */
function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}
