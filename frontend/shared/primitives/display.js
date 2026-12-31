import {selectorDisplay} from "./selector.js";

/**
 * @param {number} n Input fraction.
 * @returns {number} Fraction within the unit interval.
 */
const unit = n => Math.max(0, Math.min(1, n));

/**
 * Create a silent visual updater for a stationary primitive.
 * @param {HTMLElement} el Root holding the skin and its state attributes.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Pivot and stops.
 * @returns A handle for updating the displayed fields.
 */
export function display(el, geometry) {
  const d = el.dataset;
  const type = d.gpType;
  const start = Number(d.gpStart ?? 0);
  const sweep = Number(d.gpSweep ?? 360);
  const select = type === "selector" ? selectorDisplay(el, geometry) : null;
  const length = Number(d.gpLength);
  /** @type {Text | undefined} */
  let node;
  /** @type {number | undefined} */
  let lastBrightness;
  if (type === "fixed_display") {
    if (!Number.isInteger(length) || length < 1) throw new RangeError("Invalid display length");
    node = document.createTextNode(el.textContent);
    el.replaceChildren(node);
  }

  /**
   * Render only changed fields. Rendering never dispatches input.
   * @param {{state?:string, lit?:number|boolean, value?:number, index?:number, text?:string|number}} patch Visual fields.
   */
  function setState(patch) {
    const {state, lit, value, index, text} = patch;
    if (state !== undefined && state !== d.gpState) d.gpState = state;
    if (lit !== undefined) {
      const brightness = unit(Number(lit));
      const flag = String(brightness > 0);
      if (d.gpLit !== flag) d.gpLit = flag;
      if (brightness !== lastBrightness) {
        el.style.setProperty("--gp-lit", String(brightness));
        lastBrightness = brightness;
      }
    }
    if (value !== undefined) {
      el.style.setProperty("--gp-value", String(unit(value)));
      if (type === "gauge_radial") el.style.setProperty("--gp-angle", start + sweep * unit(value) + "deg");
    }
    if (index !== undefined) select?.(index);
    if (node && text !== undefined) {
      const next = Array.from(String(text)).slice(0, length).join("");
      if (node.data !== next) node.data = next;
    }
  }
  return {el, setState};
}
