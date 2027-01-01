/**
 * Track a single switch from contact to release. Only the first qualifying
 * movement can select a position, even when the pilot reverses direction.
 * @param {HTMLElement} el Switch root.
 * @param {PrimitiveHandlers} h Aircraft callbacks.
 * @returns Methods shared by mouse and touch gestures.
 */
export function switchGesture(el, h) {
  const d = el.dataset;
  const horizontal = d.gpAxis === "horizontal";
  const first = horizontal ? "left" : "up";
  const second = horizontal ? "right" : "down";
  let x = 0, y = 0;
  let swipeDistance = 0;
  // Consume the first deliberate direction even at an end stop.
  let resolved = false;
  /** @type {SwitchPosition | undefined} */
  let selected;

  /** @param {PointerEvent} ev Starting point for the next swipe. */
  function begin(ev) {
    x = ev.clientX;
    y = ev.clientY;
    // Measure 0.75rem once per gesture so every switch on the page feels the same.
    if (ev.pointerType !== "mouse") {
      swipeDistance = 0.75 * parseFloat(getComputedStyle(document.documentElement).fontSize);
    }
    resolved = false;
    selected = undefined;
  }

  /**
   * Resolve one request against the displayed detent without moving the artwork.
   * @param {PointerEvent} ev Mouse press or captured touch or pen sample.
   * @returns {SwitchPosition | undefined} Selected detent, if the gesture moved the lever.
   */
  function select(ev) {
    if (resolved) return selected;
    const mouse = ev.pointerType === "mouse";
    const delta = horizontal ? ev.clientX - x : ev.clientY - y;
    const cross = horizontal ? ev.clientY - y : ev.clientX - x;
    if (!mouse && (Math.abs(delta) < swipeDistance || Math.abs(delta) <= Math.abs(cross))) return;
    resolved = true;

    const current = d.gpState;
    const three = d.gpCenter === "true";
    if (current !== first && current !== second && !(three && current === "center")) return;
    // Right click normally moves up or right. Some cockpits reverse the buttons.
    const towardFirst = mouse
      ? (ev.button === (horizontal ? 0 : 2)) !== (d.gpReverseMouse === "true")
      : delta < 0;
    const target = mouse && !three
      ? (current === first ? second : first)
      : (towardFirst ? first : second);
    if (current === target) return;
    selected = three && current !== "center" ? "center" : target;
    h.onSelect?.(selected, ev, !mouse);
    return selected;
  }

  /**
   * @param {PointerEvent} ev Final pointer sample.
   * @param {boolean} cancelled Whether capture was interrupted.
   */
  function finish(ev, cancelled) {
    if (selected !== undefined) h.onSwitchRelease?.(selected, ev, cancelled);
  }
  return {begin, select, finish};
}

/**
 * @param {HTMLElement} el Maintained switch with optional center detent.
 * @returns Starting position, telemetry validation and keyboard cycling.
 */
export function switchPositions(el) {
  const {gpState, gpAxis, gpCenter} = el.dataset;
  const horizontal = gpAxis === "horizontal";
  const first = horizontal ? "left" : "up";
  const last = horizontal ? "right" : "down";
  const three = gpCenter === "true";
  const initial = gpState ?? (three ? "center" : last);
  /**
   * @param {string} value Candidate switch position from markup or DCS.
   * @returns {boolean} Whether the lever can occupy this position.
   */
  function valid(value) {
    return value === first || value === last || (three && value === "center");
  }
  if (!valid(initial)) throw new RangeError("Invalid starting switch position");

  /** @returns {SwitchPosition} Next detent for a keyboard activation. */
  function next() {
    const current = el.dataset.gpState;
    return current === last ? first : three && current === first ? "center" : last;
  }
  return {initial, valid, next};
}

/**
 * Clone each ``[data-gp-position]`` artwork inside ``.gp-layer-dynamic`` into an
 * internal ``.gp-switch-shadow`` silhouette layer placed between the base and
 * dynamic shaft so CSS can anchor and taper the shaft shadow without extra SVGs.
 * @param {HTMLElement} el Switch root element.
 */
export function prepareSwitchShadow(el) {
  if (el.querySelector(":scope > .gp-switch-shadow")) return;
  const dynamic = el.querySelector(":scope > .gp-layer-dynamic");
  if (!dynamic) return;
  const positions = Array.from(dynamic.children).filter((child) =>
    child.hasAttribute("data-gp-position")
  );
  if (positions.length === 0) return;

  const shadow = el.ownerDocument.createElement("span");
  shadow.className = "gp-switch-shadow";
  shadow.setAttribute("aria-hidden", "true");

  for (const child of positions) {
    const clone = /** @type {Element} */ (child.cloneNode(true));
    if (clone.tagName.toLowerCase() === "img") {
      clone.setAttribute("draggable", "false");
    } else {
      // Strip IDs from inline SVG clones so gradients/defs stay unique in the DOM.
      if (clone.hasAttribute("id")) clone.removeAttribute("id");
      for (const identified of Array.from(clone.querySelectorAll("[id]"))) {
        identified.removeAttribute("id");
      }
    }
    shadow.append(clone);
  }
  el.insertBefore(shadow, dynamic);
}
