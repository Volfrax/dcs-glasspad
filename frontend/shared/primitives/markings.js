/**
 * Resolve offsets from the pivot in percentage points, or clockwise degrees
 * from twelve o'clock. An explicit list replaces uniform spacing.
 * @param {DOMStringMap} data Strip or primitive attributes.
 * @param {number} count Number of anchors.
 * @param {boolean} radial Use angles instead of linear offsets.
 * @returns {number[]} One coordinate for each position, in markup order.
 */
function coordinates(data, count, radial) {
  if (data.gpStops !== undefined) {
    const stops = data.gpStops.trim().split(/[\s,]+/).map(Number);
    if (!data.gpStops.trim() || stops.length !== count || !stops.every(Number.isFinite)) {
      throw new RangeError("Supply one finite coordinate per position");
    }
    return stops;
  }
  const start = Number(data.gpStart ?? 0);
  const sweep = Number(data.gpSweep ?? 360);
  const span = Number(data.gpSpan ?? (count ? 100 - 100 / count : 0));
  if (![start, sweep, span].every(Number.isFinite) || span < 0 || (radial && !(sweep > 0 && sweep <= 360))) {
    throw new RangeError("Invalid marking range");
  }
  return Array.from({length: count}, (_, i) => {
    if (radial) return start + sweep * i / (sweep === 360 ? count : Math.max(1, count - 1));
    return count === 1 ? 0 : span * (i / (count - 1) - .5);
  });
}

/**
 * Mount stationary siblings in the same coordinate space as the hardware.
 * @param {HTMLElement} el Primitive filling the assembly.
 * @param {number} count Selector detents, or NaN for other controls.
 * @returns {{x:number, y:number, points:number[]}} Pivot percentages and detent offsets.
 */
export function layoutMarks(el, count) {
  const d = el.dataset;
  const x = Number(d.gpOriginX ?? 50), y = Number(d.gpOriginY ?? 50);
  if (![x, y].every(n => n >= 0 && n <= 100)) throw new RangeError("Invalid control origin");
  const radial = d.gpVariant === "circular";
  const axis = radial ? "radial" : d.gpAxis || "vertical";
  const n = d.gpType === "selector" ? count : d.gpType === "switch" ? (d.gpCenter === "true" ? 3 : 2) : 0;
  const points = n ? coordinates(d, n, radial) : [];
  const origin = axis === "horizontal" ? x : y;
  if (!radial && points.some((p, i) => origin + p < 0 || origin + p > 100 || (i && p <= points[i - 1]))) {
    throw new RangeError("Linear stops must increase within the control bounds");
  }
  if (radial && new Set(points.map(p => (p % 360 + 360) % 360)).size !== n) {
    throw new RangeError("Circular stops must be distinct");
  }
  const box = el.parentElement;
  const assembly = box?.classList.contains("gp-assembly") ? box : null;
  if (assembly || d.gpOriginX !== undefined || d.gpOriginY !== undefined) {
    const target = assembly || el;
    target.style.setProperty("--gp-origin-x", x + "%");
    target.style.setProperty("--gp-origin-y", y + "%");
  }
  for (const strip of assembly?.querySelectorAll(":scope > .gp-strip") ?? []) {
    if (!(strip instanceof HTMLElement)) continue;
    const linked = strip.hasAttribute("data-gp-linked");
    const direction = linked ? axis : strip.dataset.gpAxis || "vertical";
    const labels = Array.from(strip.children);
    const offsets = linked ? points : coordinates(strip.dataset, labels.length, direction === "radial");
    if (linked && (!n || labels.length !== n)) throw new RangeError("Linked markings need one label per stop");
    strip.dataset.gpAxis = direction;
    labels.forEach((label, i) => {
      if (!(label instanceof HTMLElement)) return;
      label.style.setProperty("--gp-anchor", offsets[i] + (direction === "radial" ? "deg" : "%"));
    });
  }
  return {x, y, points};
}
