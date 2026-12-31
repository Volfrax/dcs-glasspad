import {hatHit} from "./hat.js";
import {selectorHit} from "./selector.js";
import {switchGesture} from "./switch.js";

/**
 * Bind one pointer per control. Independent controls can operate concurrently.
 * @param {HTMLElement} el Hit surface.
 * @param {PrimitiveHandlers} h Input callbacks.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Shared pivot and detents.
 */
export function bindPointer(el, h, geometry) {
  const d = el.dataset;
  const type = d.gpType;
  const horizontal = d.gpAxis === "horizontal";
  const isSwitch = type === "switch";
  const gesture = isSwitch ? switchGesture(el, h) : null;
  const selector = type === "selector" ? selectorHit(el, geometry) : null;
  /** @type {number | null} */
  let owner = null;
  /** @type {ContactPosition} */
  let last;
  /** @type {DOMRect} */
  let rect;

  /**
   * @param {PointerEvent} ev Pointer in viewport coordinates.
   * @returns {boolean} Outside the hit surface.
   */
  function outside(ev) {
    return ev.clientX < rect.left || ev.clientX > rect.right || ev.clientY < rect.top || ev.clientY > rect.bottom;
  }

  /**
   * @param {PointerEvent} ev Current sample.
   * @returns {ContactPosition} Direction or detent index.
   */
  function hit(ev) {
    if (selector) return selector(ev, rect);
    const u = (ev.clientX - rect.left) / rect.width;
    const v = (ev.clientY - rect.top) / rect.height;
    const axis = horizontal ? u : v;
    if (type === "hat_4") return hatHit(u, v);
    if (type === "button") return "down";
    if (isSwitch && d.gpCenter === "true" && axis >= 1/3 && axis < 2/3) return "center";
    return horizontal ? (axis < .5 ? "left" : "right") : (axis < .5 ? "up" : "down");
  }

  /** @param {PointerEvent} ev Latest point. Emit each newly crossed position once. */
  function sample(ev) {
    const next = hit(ev);
    if (next === last) return;
    last = next;
    h.onSelect?.(next, ev);
  }

  /**
   * @param {PointerEvent} ev Final pointer sample.
   * @param {boolean} cancel Suppress tap commitment.
   */
  function end(ev, cancel) {
    if (owner !== ev.pointerId) return;
    if (!cancel && (selector || isSwitch)) {
      if (selector) sample(ev);
      else if (gesture) last = gesture.select(ev) ?? last;
    }
    owner = null;
    delete d.gpDragging;
    if (el.hasPointerCapture(ev.pointerId)) el.releasePointerCapture(ev.pointerId);
    gesture?.finish(ev, cancel);
    h.onRelease?.(last, ev, cancel);
  }

  if (isSwitch) el.addEventListener("contextmenu", ev => ev.preventDefault());
  el.addEventListener("pointerdown", ev => {
    const secondary = isSwitch && ev.pointerType === "mouse" && ev.button === 2;
    if (owner !== null || (ev.button !== 0 && !secondary)) return;
    ev.preventDefault();
    el.setPointerCapture(ev.pointerId);
    owner = ev.pointerId;
    rect = el.getBoundingClientRect();
    d.gpDragging = "true";
    gesture?.begin(ev);
    last = hit(ev);
    h.onPress?.(last, ev);
    if (gesture && ev.pointerType === "mouse") last = gesture.select(ev) ?? last;
    if (selector || type === "hat_4") h.onSelect?.(last, ev);
  });
  el.addEventListener("pointermove", ev => {
    if (owner !== ev.pointerId) return;
    if (d.gpCancelOutside === "true" && outside(ev)) return end(ev, true);
    if (gesture) last = gesture.select(ev) ?? last;
    else if (selector || type === "hat_4" || type === "rocker") sample(ev);
  });
  el.addEventListener("pointerup", ev => end(ev, d.gpCancelOutside === "true" && outside(ev)));
  el.addEventListener("pointercancel", ev => end(ev, true));
  el.addEventListener("lostpointercapture", ev => end(ev, true));
  // Native keyboard and accessibility clicks have no corresponding pointer gesture.
  el.addEventListener("click", ev => {
    if (ev.detail || owner !== null) return;
    if (!(ev.target instanceof Element)) return;
    const stop = ev.target.closest("[data-gp-index]");
    if (selector && stop) h.onSelect?.(Number(stop.getAttribute("data-gp-index")), ev);
    if (isSwitch) h.onSelect?.(null, ev, false);
  });
}
