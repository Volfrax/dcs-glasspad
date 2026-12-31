/*
 * Shared helper utilities for Panel Studio workbench controllers.
 */

/**
 * Look up a required DOM element in the outer workbench document.
 * @template {new (...args: never[]) => Element} T
 * @param {string} id Element ID to query.
 * @param {T} ctor Expected element constructor (e.g. ``HTMLInputElement``).
 * @param {ParentNode} [root] Optional subtree to search inside.
 * @returns {InstanceType<T>} Matched element instance.
 */
export function requireEl(id, ctor, root = document) {
  const el = root.querySelector(`#${CSS.escape(id)}`);
  if (!(el instanceof ctor)) {
    throw new Error(`Required element "#${id}" is missing or not an instance of ${ctor.name}.`);
  }
  return /** @type {InstanceType<T>} */ (el);
}

/**
 * Look up an optional DOM element in the outer workbench document.
 * @template {new (...args: never[]) => Element} T
 * @param {string} id Element ID to query.
 * @param {T} ctor Expected element constructor.
 * @param {ParentNode} [root] Optional subtree to search inside.
 * @returns {InstanceType<T> | null} Matched element instance, or null when absent.
 */
export function optionalEl(id, ctor, root = document) {
  const el = root.querySelector(`#${CSS.escape(id)}`);
  return el instanceof ctor ? /** @type {InstanceType<T>} */ (el) : null;
}

/**
 * Parse a CSS-style aspect ratio string such as ``"160 / 100"`` or ``"1"``.
 * @param {string | undefined} raw Raw ratio text from ``pack.json``.
 * @returns {[number, number]} Positive ``[width, height]`` pair (defaults to ``[1, 1]``).
 */
export function parseAspectRatio(raw) {
  if (!raw || typeof raw !== "string") return [1, 1];
  const parts = raw.split("/").map((p) => Number(p.trim()));
  if (parts.length === 1 && Number.isFinite(parts[0]) && parts[0] > 0) {
    return [parts[0], 1];
  }
  if (
    parts.length === 2 &&
    Number.isFinite(parts[0]) &&
    Number.isFinite(parts[1]) &&
    parts[0] > 0 &&
    parts[1] > 0
  ) {
    return [parts[0], parts[1]];
  }
  return [1, 1];
}

/**
 * Compute explicit pixel dimensions for a stage hero box from a slider size.
 * - ``"height"`` mode sets the vertical length directly (used by rockers and vertical switches).
 * - ``"button"`` mode matches the classic studio button sizing where wide buttons
 *   scale horizontally relative to a square reference height.
 * @param {number} sizePx Slider value in CSS pixels.
 * @param {string | undefined} aspect Aspect ratio string (e.g. ``"160 / 100"``).
 * @param {"height" | "button"} mode Sizing rule to apply.
 * @returns {{ widthPx: number, heightPx: number }} Rounded explicit box dimensions.
 */
export function computeBoxDimensions(sizePx, aspect, mode) {
  const [rw, rh] = parseAspectRatio(aspect);
  const ratio = rw / rh;
  if (mode === "button") {
    if (ratio > 1.01) {
      const widthPx = sizePx * 1.45;
      return { widthPx: Math.round(widthPx), heightPx: Math.round(widthPx / ratio) };
    }
    return { widthPx: Math.round(sizePx), heightPx: Math.round(sizePx / ratio) };
  }
  if (ratio > 1.01) {
    // Keep horizontal rockers/switches readable by using the slider as the major axis.
    return { widthPx: Math.round(sizePx), heightPx: Math.round(sizePx / ratio) };
  }
  return { widthPx: Math.round(sizePx * ratio), heightPx: Math.round(sizePx) };
}

/**
 * Resolve a pack stylesheet or template path relative to the pack's base URL,
 * appending a cache-busting query token so reloads pick up edits immediately.
 * @param {string} relOrAbs Relative path (e.g. ``"./skins/btn.css"``) or root/absolute URL.
 * @param {string} baseUrl Pack base URL ending in ``/``.
 * @param {number} cacheKey Monotonic cache-busting counter.
 * @returns {string} Resolved URL with ``v=<cacheKey>`` appended.
 */
export function resolvePackUrl(relOrAbs, baseUrl, cacheKey) {
  const resolved = new URL(relOrAbs, new URL(baseUrl, window.location.origin));
  resolved.searchParams.set("v", String(cacheKey));
  return resolved.origin === window.location.origin
    ? `${resolved.pathname}${resolved.search}${resolved.hash}`
    : resolved.href;
}

/**
 * Register an event listener and push its disposer into ``cleanups``.
 * @param {EventTarget} target Element or object to listen on.
 * @param {string} type Event name.
 * @param {EventListenerOrEventListenerObject} listener Callback handler.
 * @param {Array<() => void>} cleanups Disposer list drained on ``destroy()``.
 */
export function listen(target, type, listener, cleanups) {
  target.addEventListener(type, listener);
  cleanups.push(() => target.removeEventListener(type, listener));
}
