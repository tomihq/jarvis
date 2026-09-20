/**
 * Deterministic HUD widget layout + localStorage persistence.
 * Free-drag stays free; cold start / F5 never stacks widgets on top of each other.
 */

export const LAYOUT_STORAGE_KEY = "jarvis.scene.widgetLayout.v1";

const DEFAULTS = Object.freeze({
  padX: 24,
  padY: 96,
  gap: 14,
  fallbackWidth: 280,
  fallbackHeight: 120,
});

/**
 * @typedef {object} LayoutItem
 * @property {string} id
 * @property {"left" | "right"} column
 * @property {number} width
 * @property {number} height
 */

/**
 * Stack widgets in left / right columns — stable order, no overlaps.
 *
 * @param {LayoutItem[]} items
 * @param {{ rootWidth: number, rootHeight?: number, padX?: number, padY?: number, gap?: number }} viewport
 * @returns {Map<string, { x: number, y: number, width: number, height: number }>}
 */
export function planColumnLayout(items, viewport) {
  const padX = viewport.padX ?? DEFAULTS.padX;
  const padY = viewport.padY ?? DEFAULTS.padY;
  const gap = viewport.gap ?? DEFAULTS.gap;
  const rootW = Math.max(1, viewport.rootWidth || 800);

  const left = items.filter((i) => i.column !== "right");
  const right = items.filter((i) => i.column === "right");

  const leftWidth = left.length
    ? Math.max(...left.map((i) => i.width || DEFAULTS.fallbackWidth))
    : DEFAULTS.fallbackWidth;
  const rightWidth = right.length
    ? Math.max(...right.map((i) => i.width || DEFAULTS.fallbackWidth))
    : DEFAULTS.fallbackWidth;

  /** @type {Map<string, { x: number, y: number, width: number, height: number }>} */
  const out = new Map();

  let yL = padY;
  for (const item of left) {
    const w = item.width || leftWidth;
    const h = item.height || DEFAULTS.fallbackHeight;
    out.set(item.id, { x: padX, y: yL, width: w, height: h });
    yL += h + gap;
  }

  let yR = padY;
  const rightX = Math.max(padX, rootW - padX - rightWidth);
  for (const item of right) {
    const w = item.width || rightWidth;
    const h = item.height || DEFAULTS.fallbackHeight;
    out.set(item.id, { x: rightX, y: yR, width: w, height: h });
    yR += h + gap;
  }

  return out;
}

/**
 * @param {object | null | undefined} storage
 * @returns {Record<string, { x: number, y: number, width?: number, height?: number }>}
 */
export function loadSavedLayout(storage = defaultStorage()) {
  if (!storage || typeof storage.getItem !== "function") return {};
  try {
    const raw = storage.getItem(LAYOUT_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    /** @type {Record<string, { x: number, y: number, width?: number, height?: number }>} */
    const out = {};
    for (const [id, entry] of Object.entries(parsed)) {
      if (!entry || typeof entry !== "object") continue;
      const x = Number(entry.x);
      const y = Number(entry.y);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      out[id] = {
        x,
        y,
        ...(Number.isFinite(Number(entry.width)) ? { width: Number(entry.width) } : {}),
        ...(Number.isFinite(Number(entry.height))
          ? { height: Number(entry.height) }
          : {}),
      };
    }
    return out;
  } catch (_) {
    return {};
  }
}

/**
 * Persist geometry for all (or one) scene widgets.
 * @param {import('./scene.js').Scene} scene
 * @param {object | null | undefined} storage
 */
export function saveSceneLayout(scene, storage = defaultStorage()) {
  if (!scene || !storage || typeof storage.setItem !== "function") return;
  const prev = loadSavedLayout(storage);
  const next = { ...prev };
  for (const obj of scene.all()) {
    if (obj.type !== "widget") continue;
    next[obj.id] = {
      x: obj.position.x,
      y: obj.position.y,
      width: obj.width,
      height: obj.height,
    };
  }
  try {
    storage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify(next));
  } catch (_) {
    /* quota / private mode */
  }
}

/**
 * Drop persisted widget geometry (next adopt / reset uses column plan only).
 * @param {object | null | undefined} storage
 */
export function clearSavedLayout(storage = defaultStorage()) {
  if (!storage || typeof storage.removeItem !== "function") return;
  try {
    storage.removeItem(LAYOUT_STORAGE_KEY);
  } catch (_) {
    /* private mode */
  }
}

/**
 * Keep a box inside the scene root, optionally inset from the edges
 * so widgets never sit flush in hard-to-reach corners.
 *
 * @param {{ x: number, y: number }} position
 * @param {{ width: number, height: number }} size
 * @param {{ width: number, height: number }} root
 * @param {{ margin?: number | { x?: number, y?: number } }} [opts]
 */
export function clampPosition(position, size, root, opts = {}) {
  const raw = opts.margin ?? 0;
  const mx = typeof raw === "number" ? raw : Number(raw.x) || 0;
  const my = typeof raw === "number" ? raw : Number(raw.y) || 0;
  const minX = Math.max(0, mx);
  const minY = Math.max(0, my);
  const maxX = Math.max(minX, (root.width || 0) - (size.width || 0) - mx);
  const maxY = Math.max(minY, (root.height || 0) - (size.height || 0) - my);
  return {
    x: Math.min(Math.max(minX, position.x), maxX),
    y: Math.min(Math.max(minY, position.y), maxY),
  };
}

function defaultStorage() {
  try {
    return typeof localStorage !== "undefined" ? localStorage : null;
  } catch (_) {
    return null;
  }
}
