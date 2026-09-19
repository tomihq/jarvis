import { SceneObject } from "../scene_object.js";

/**
 * Product HUD widget — same mutable geometric figure as any SceneObject.
 * Content (spotify, weather, pepe, …) lives in the host DOM / metadata;
 * InteractionEngine only sees a box it can move and scale.
 *
 * Hosted panels keep their own layout CSS. We never apply `.scene-object`
 * flex-centering / fixed height — that crushed the HUD chrome.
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
    super({
      ...descriptor,
      type: "widget",
      width:
        descriptor.width ??
        readSize(host, "offsetWidth") ??
        readSize(host, "clientWidth") ??
        220,
      height:
        descriptor.height ??
        readSize(host, "offsetHeight") ??
        readSize(host, "clientHeight") ??
        160,
      metadata,
    });
    /** @type {object | null} */
    this._hostElement = host;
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

  /** Hosted panels: position/width only; height follows content. */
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
    this.element.style.height = "auto";
    this.element.style.maxHeight = "none";
    this.element.style.overflow = "visible";
    this.element.style.boxSizing = "border-box";
    this.element.style.transform = `translate(${x}px, ${y}px)`;
    this.element.style.zIndex = "21";
    this.element.classList?.toggle?.("is-interactive", this.interactive);
    this.element.classList?.toggle?.("is-hovered", Boolean(this.hovered));
    this.element.classList?.toggle?.("is-grabbed", Boolean(this.grabbed));
    this._syncHeightFromDom();
  }

  /**
   * Scale width; height re-syncs from content after layout.
   * @param {number} factor
   * @param {{ min?: number, max?: number }} [limits]
   */
  scaleBy(factor, limits = {}) {
    if (!this._hostElement) {
      super.scaleBy(factor, limits);
      return;
    }
    if (!(factor > 0) || !Number.isFinite(factor)) return;
    const min = limits.min ?? 160;
    const max = limits.max ?? 900;
    const cx = this.position.x + this.width / 2;
    const cy = this.position.y + this.height / 2;
    const nextW = Math.min(max, Math.max(min, this.width * factor));
    this.width = nextW;
    if (this.element?.style) {
      this.element.style.width = `${nextW}px`;
    }
    this._syncHeightFromDom();
    this.position = {
      x: cx - nextW / 2,
      y: cy - this.height / 2,
    };
  }

  _syncHeightFromDom() {
    const el = this.element;
    if (!el) return;
    const h =
      (typeof el.offsetHeight === "number" && el.offsetHeight > 0
        ? el.offsetHeight
        : null) ??
      (typeof el.clientHeight === "number" && el.clientHeight > 0
        ? el.clientHeight
        : null);
    if (h != null) {
      this.height = h;
    }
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
