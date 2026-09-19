import { SceneObject } from "../scene_object.js";

/** Absolute floor so a broken measure never allows a postage-stamp panel. */
const ABS_MIN_WIDTH = 160;
const ABS_MIN_HEIGHT = 96;
const ABS_MAX = 900;

/**
 * Product HUD widget — same mutable geometric figure as any SceneObject.
 * Content (spotify, weather, pepe, …) lives in the host DOM / metadata;
 * InteractionEngine only sees a box it can move and scale.
 *
 * Geometry is unidirectional:
 *   Scene width/height → render() → DOM (overflow inside the box).
 * There is no DOM → Scene height sync.
 *
 * minWidth / minHeight are the content-sized floor (measured at adopt):
 * the user cannot shrink past what the panel needs to show its chrome.
 */
export class WidgetObject extends SceneObject {
  /**
   * @param {object} descriptor
   * @param {string} descriptor.id
   * @param {string} [descriptor.type]
   * @param {{ x: number, y: number }} [descriptor.position]
   * @param {boolean} [descriptor.interactive]
   * @param {object} [descriptor.metadata]
   * @param {number} [descriptor.width]
   * @param {number} [descriptor.height]
   * @param {number} [descriptor.minWidth]
   * @param {number} [descriptor.minHeight]
   * @param {object} [descriptor.hostElement] existing DOM node to host
   * @param {object} [descriptor.element] alias of hostElement
   * @param {(tag: string) => object} [descriptor.createElement]
   */
  constructor(descriptor) {
    const host = descriptor.hostElement || descriptor.element || null;
    const metadata = {
      kind: descriptor.metadata?.kind || descriptor.type || "widget",
      ...(descriptor.metadata || {}),
    };
    const naturalW =
      descriptor.width ??
      readSize(host, "offsetWidth") ??
      readSize(host, "clientWidth") ??
      220;
    const naturalH =
      descriptor.height ??
      readSize(host, "offsetHeight") ??
      readSize(host, "clientHeight") ??
      160;

    // Content floor only for hosted panels (or explicit descriptor mins).
    // Non-hosted figures keep a small absolute floor and their declared size.
    let minWidth;
    let minHeight;
    let width = naturalW;
    let height = naturalH;
    if (host || descriptor.minWidth != null || descriptor.minHeight != null) {
      minWidth = Math.max(
        ABS_MIN_WIDTH,
        Number(descriptor.minWidth) > 0 ? Number(descriptor.minWidth) : naturalW
      );
      minHeight = Math.max(
        ABS_MIN_HEIGHT,
        Number(descriptor.minHeight) > 0 ? Number(descriptor.minHeight) : naturalH
      );
      width = Math.max(naturalW, minWidth);
      height = Math.max(naturalH, minHeight);
    } else {
      minWidth = ABS_MIN_WIDTH;
      minHeight = ABS_MIN_HEIGHT;
    }

    super({
      ...descriptor,
      type: "widget",
      width,
      height,
      metadata,
    });
    /** @type {object | null} */
    this._hostElement = host;
    /** @type {number} content floor — cannot shrink below */
    this.minWidth = minWidth;
    /** @type {number} content floor — cannot shrink below */
    this.minHeight = minHeight;
  }

  get hosted() {
    return Boolean(this._hostElement);
  }

  /**
   * @param {object} root
   */
  attach(root) {
    if (this._hostElement) {
      this.element = this._hostElement;
      // Lightweight marker only — do NOT add `.scene-object` (flex + center).
      addClass(this.element, "scene-figure");
      if (this.element.dataset) {
        this.element.dataset.id = this.id;
        this.element.dataset.type = this.type;
      }
      this.element.style = this.element.style || {};
      this._root = root;
      if (
        typeof root.appendChild === "function" &&
        this.element.parentNode !== root
      ) {
        root.appendChild(this.element);
      }
      this.render();
      return;
    }
    super.attach(root);
    if (this.element) {
      this.element.classList?.add?.("scene-object--widget");
    }
  }

  /**
   * Scene geometry → DOM. Hosted panels get explicit width/height;
   * content adapts inside via overflow (no inverse DOM sync).
   */
  render() {
    if (!this._hostElement) {
      super.render();
      return;
    }
    if (!this.element || !this.element.style) return;
    const { x, y } = this.position;
    this.element.style.position = "absolute";
    this.element.style.left = "0";
    this.element.style.top = "0";
    this.element.style.right = "auto";
    this.element.style.bottom = "auto";
    this.element.style.margin = "0";
    this.element.style.width = `${this.width}px`;
    this.element.style.height = `${this.height}px`;
    this.element.style.maxHeight = "none";
    this.element.style.overflow = "auto";
    this.element.style.boxSizing = "border-box";
    this.element.style.transform = `translate(${x}px, ${y}px)`;
    this.element.style.zIndex = "21";
    this.element.classList?.toggle?.("is-interactive", this.interactive);
    this.element.classList?.toggle?.("is-hovered", Boolean(this.hovered));
    this.element.classList?.toggle?.("is-grabbed", Boolean(this.grabbed));
    this.element.classList?.toggle?.("is-resizing", Boolean(this.activeCorner));
    this._syncChrome();
  }

  /**
   * Full 2D corner resize — hosted panels clamp to content min size.
   * @param {"tl"|"tr"|"bl"|"br"} corner
   * @param {{ x: number, y: number }} point
   * @param {{ min?: number, max?: number, minWidth?: number, minHeight?: number }} [limits]
   */
  resizeFromCorner(corner, point, limits = {}) {
    if (!this._hostElement) {
      super.resizeFromCorner(corner, point, {
        min: 48,
        max: ABS_MAX,
        ...limits,
      });
      return;
    }
    super.resizeFromCorner(corner, point, {
      max: ABS_MAX,
      ...limits,
      minWidth: limits.minWidth ?? this.minWidth,
      minHeight: limits.minHeight ?? this.minHeight,
    });
  }

  /**
   * Uniform scale about center — hosted panels use the same content floor.
   * @param {number} factor
   * @param {{ min?: number, max?: number, minWidth?: number, minHeight?: number }} [limits]
   */
  scaleBy(factor, limits = {}) {
    if (!this._hostElement) {
      super.scaleBy(factor, { min: 48, max: ABS_MAX, ...limits });
      return;
    }
    super.scaleBy(factor, {
      max: ABS_MAX,
      ...limits,
      minWidth: limits.minWidth ?? this.minWidth,
      minHeight: limits.minHeight ?? this.minHeight,
    });
  }
}

/**
 * @param {object | null} el
 * @param {string} key
 * @returns {number | null}
 */
function readSize(el, key) {
  if (!el) return null;
  const value = el[key];
  return typeof value === "number" && value > 0 ? value : null;
}

/**
 * @param {object} el
 * @param {string} name
 */
function addClass(el, name) {
  if (!el) return;
  if (el.classList?.add) {
    el.classList.add(name);
    return;
  }
  const classes = String(el.className || "")
    .split(/\s+/)
    .filter(Boolean);
  if (!classes.includes(name)) classes.push(name);
  el.className = classes.join(" ");
}
