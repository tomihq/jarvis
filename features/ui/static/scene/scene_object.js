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
    /** @type {number} paint / hit-test stack (higher = on top) */
    this.zIndex = 21;
    /** @type {boolean} hand pointer over this object */
    this.hovered = false;
    /** @type {boolean} currently grabbed */
    this.grabbed = false;
    /** @type {"tl"|"tr"|"bl"|"br"|null} active resize corner while grabbed */
    this.activeCorner = null;
    this._createElement =
      createElement ||
      (typeof document !== "undefined"
        ? (tag) => document.createElement(tag)
        : null);
    /** @type {object | null} */
    this.element = null;
    /** @type {object | null} */
    this._root = null;
    /** @type {object | null} */
    this._chromeEl = null;
    /** @type {object | null} */
    this._chromeChip = null;
    /** @type {Map<string, object> | null} */
    this._chromeHandles = null;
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
    this.element.style.zIndex = String(this.zIndex);
    this.element.classList?.toggle?.("is-interactive", this.interactive);
    this.element.classList?.toggle?.("is-hovered", Boolean(this.hovered));
    this.element.classList?.toggle?.("is-grabbed", Boolean(this.grabbed));
    this.element.classList?.toggle?.("is-resizing", Boolean(this.activeCorner));
    // Only paint a label when the box has no rich children (plain figures).
    const childCount = this.element.childElementCount;
    if (
      this.metadata.label != null &&
      "textContent" in this.element &&
      !(typeof childCount === "number" && childCount > 0) &&
      !this._chromeEl
    ) {
      this.element.textContent = String(this.metadata.label);
    }
    this._syncChrome();
  }

  /**
   * Grab affordance: corner handles + MOVE/RESIZE chip.
   * No-op in headless mocks without appendChild.
   */
  _syncChrome() {
    if (!this.element || !this._createElement) return;
    if (typeof this.element.appendChild !== "function") return;

    if (!this._chromeEl) {
      const chrome = this._createElement("div");
      chrome.className = "scene-chrome";
      chrome.setAttribute?.("aria-hidden", "true");

      const chip = this._createElement("div");
      chip.className = "scene-chrome__chip";
      chrome.appendChild?.(chip);

      /** @type {Map<string, object>} */
      const handles = new Map();
      for (const corner of ["tl", "tr", "bl", "br"]) {
        const handle = this._createElement("span");
        handle.className = `scene-handle scene-handle--${corner}`;
        if (handle.dataset) handle.dataset.corner = corner;
        chrome.appendChild?.(handle);
        handles.set(corner, handle);
      }

      this.element.appendChild(chrome);
      this._chromeEl = chrome;
      this._chromeChip = chip;
      this._chromeHandles = handles;
    }

    const show = Boolean(this.grabbed);
    this._chromeEl.classList?.toggle?.("is-visible", show);
    this._chromeEl.classList?.toggle?.("is-resizing", Boolean(this.activeCorner));
    if (this._chromeChip) {
      this._chromeChip.textContent = this.activeCorner ? "RESIZE" : "MOVE";
    }
    if (this._chromeHandles) {
      for (const [corner, handle] of this._chromeHandles) {
        handle.classList?.toggle?.("is-active", this.activeCorner === corner);
      }
    }
  }

  /**
   * Uniform scale about the figure center. Keeps hit-test bounds in sync.
   * @param {number} factor
   * @param {{ min?: number, max?: number, minWidth?: number, minHeight?: number, maxWidth?: number, maxHeight?: number }} [limits]
   */
  scaleBy(factor, limits = {}) {
    if (!(factor > 0) || !Number.isFinite(factor)) return;
    const { minW, minH, maxW, maxH } = sizeLimits(limits);
    const cx = this.position.x + this.width / 2;
    const cy = this.position.y + this.height / 2;
    const nextW = clamp(this.width * factor, minW, maxW);
    const nextH = clamp(this.height * factor, minH, maxH);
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
   * @param {{ min?: number, max?: number, minWidth?: number, minHeight?: number, maxWidth?: number, maxHeight?: number }} [limits]
   */
  resizeFromCorner(corner, point, limits = {}) {
    if (!point || typeof point.x !== "number" || typeof point.y !== "number") {
      return;
    }
    const { minW, minH, maxW, maxH } = sizeLimits(limits);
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

    if (right - left < minW) {
      if (corner === "tl" || corner === "bl") left = right - minW;
      else right = left + minW;
    }
    if (bottom - top < minH) {
      if (corner === "tl" || corner === "tr") top = bottom - minH;
      else bottom = top + minH;
    }
    if (right - left > maxW) {
      if (corner === "tl" || corner === "bl") left = right - maxW;
      else right = left + maxW;
    }
    if (bottom - top > maxH) {
      if (corner === "tl" || corner === "tr") top = bottom - maxH;
      else bottom = top + maxH;
    }

    this.position = { x: left, y: top };
    this.width = right - left;
    this.height = bottom - top;
  }

  /**
   * Scene-space point for a corner id.
   * @param {"tl"|"tr"|"bl"|"br"} corner
   * @returns {{ x: number, y: number }}
   */
  cornerPoint(corner) {
    const b = this.getBounds();
    switch (corner) {
      case "tl":
        return { x: b.x, y: b.y };
      case "tr":
        return { x: b.x + b.width, y: b.y };
      case "bl":
        return { x: b.x, y: b.y + b.height };
      case "br":
      default:
        return { x: b.x + b.width, y: b.y + b.height };
    }
  }

  /**
   * Nearest corner id to a point (for helper latch).
   * @param {{ x: number, y: number }} point
   * @returns {"tl"|"tr"|"bl"|"br"}
   */
  nearestCorner(point) {
    /** @type {Array<"tl"|"tr"|"bl"|"br">} */
    const ids = ["tl", "tr", "bl", "br"];
    let best = /** @type {"tl"|"tr"|"bl"|"br"} */ ("br");
    let bestDist = Infinity;
    for (const id of ids) {
      const c = this.cornerPoint(id);
      const dx = c.x - point.x;
      const dy = c.y - point.y;
      const d = dx * dx + dy * dy;
      if (d < bestDist) {
        bestDist = d;
        best = id;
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

/**
 * @param {{ min?: number, max?: number, minWidth?: number, minHeight?: number, maxWidth?: number, maxHeight?: number }} limits
 */
function sizeLimits(limits = {}) {
  const fallbackMin = limits.min ?? 48;
  const fallbackMax = limits.max ?? 900;
  return {
    minW: limits.minWidth ?? fallbackMin,
    minH: limits.minHeight ?? fallbackMin,
    maxW: limits.maxWidth ?? fallbackMax,
    maxH: limits.maxHeight ?? fallbackMax,
  };
}
