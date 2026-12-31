/**
 * Find the closest marked or explicitly targeted detent.
 * @param {HTMLElement} el Selector surface.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Pivot and stops.
 * @returns {(event: PointerEvent, rect: DOMRect) => number} Hit test for the captured pointer.
 */
export function selectorHit(el, geometry) {
  const d = el.dataset;
  const horizontal = d.gpAxis === "horizontal";
  const circular = d.gpVariant === "circular";
  const physicalAngles = el.parentElement?.classList.contains("gp-assembly") ||
    d.gpStops !== undefined || d.gpOriginX !== undefined || d.gpOriginY !== undefined;
  return (ev, rect) => {
    const u = (ev.clientX - rect.left) / rect.width;
    const v = (ev.clientY - rect.top) / rect.height;
    const axis = horizontal ? u : v;
    const stop = document.elementFromPoint(ev.clientX, ev.clientY)?.closest("[data-gp-index]");
    if (stop && el.contains(stop)) return Number(stop.getAttribute("data-gp-index"));
    // The unmarked selector uses equal bands or normalized polar coordinates.
    // A marked dial needs screen-space angles even on a rectangular canvas.
    // Compare in the same space as the artwork. Angular distance wraps at north.
    const dx = (u - geometry.x / 100) * (physicalAngles ? rect.width : 1);
    const dy = (v - geometry.y / 100) * (physicalAngles ? rect.height : 1);
    const coordinate = circular ? Math.atan2(dx, -dy) * 180 / Math.PI
      : axis * 100 - (horizontal ? geometry.x : geometry.y);
    let nearest = 0, best = Infinity;
    for (const [i, point] of geometry.points.entries()) {
      const delta = Math.abs(coordinate - point);
      const distance = circular ? Math.min(delta % 360, 360 - delta % 360) : delta;
      if (distance <= best) {
        nearest = i;
        best = distance;
      }
    }
    return nearest;
  };
}

/**
 * Connect the selector artwork to the same coordinates as its hit test.
 * @param {HTMLElement} el Selector root.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Pivot and stops.
 * @returns {(index: number) => void} Show one detent or clear it with -1.
 */
export function selectorDisplay(el, geometry) {
  const d = el.dataset;
  const count = Number(d.gpCount);
  const circular = d.gpVariant === "circular";
  const start = Number(d.gpStart ?? 0);
  const sweep = Number(d.gpSweep ?? 360);
  const stops = [...el.querySelectorAll("[data-gp-index]")];
  return index => {
    if (String(index) === d.gpSelected) return;
    if (!Number.isInteger(index) || index < -1 || index >= count) throw new RangeError("Invalid detent");
    d.gpSelected = String(index);
    for (const stop of stops) stop.setAttribute("data-gp-active", String(index >= 0 && Number(stop.getAttribute("data-gp-index")) === index));
    if (index < 0) return;
    const origin = d.gpAxis === "horizontal" ? geometry.x : geometry.y;
    const pos = circular ? (index + .5) * 100 / count : origin + geometry.points[index];
    const angle = circular ? geometry.points[index] : start + sweep * index / (sweep === 360 ? count : count - 1);
    el.style.setProperty("--gp-pos", pos + "%");
    el.style.setProperty("--gp-angle", angle + "deg");
  };
}
