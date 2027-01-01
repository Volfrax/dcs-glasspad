/** @type {WeakMap<Document, Promise<void>>} One filter request per document. */
const loading = new WeakMap();
let nextFilterId = 0;

/**
 * Install the bevel in the control's document so WebKit can resolve a local
 * fragment. Studio renders inside an iframe with its own document and IDs.
 * @param {HTMLElement} root Mounted control that may contain beveled parts.
 * @returns {Promise<void>} Resolves without blocking control input or shadows.
 */
export async function prepareLighting(root) {
  const doc = root.ownerDocument;
  if (!root.matches(".gp-bevel") && !root.querySelector(".gp-bevel")) return;
  let ready = loading.get(doc);
  if (!ready) {
    ready = installFilter(doc);
    loading.set(doc, ready);
  }
  await ready;
  refreshBevel(root);
}

/** @param {Document} doc Panel document receiving the shared SVG definition. */
async function installFilter(doc) {
  try {
    const response = await fetch(new URL("./bevel.svg", import.meta.url));
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const source = new DOMParser().parseFromString(await response.text(), "image/svg+xml");
    const filter = source.querySelector("svg > filter#inner");
    if (!filter) throw new Error("Missing inner bevel filter");

    // Keep the definition in the rendering tree without occupying panel space.
    const ns = "http://www.w3.org/2000/svg";
    const svg = doc.createElementNS(ns, "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.style.cssText = "position:absolute;width:0;height:0;pointer-events:none";
    const local = doc.importNode(filter, true);
    local.id = "gp-inner-bevel";
    svg.appendChild(doc.createElementNS(ns, "defs")).append(local);
    doc.body.append(svg);
    doc.documentElement.setAttribute("data-gp-bevel-ready", "");
  } catch (error) {
    console.warn("GlassPad could not load the inner bevel. Cast shadows remain available.", error);
    loading.delete(doc);
  }
}

/**
 * Apply optional per-control lighting without changing the shared definition.
 * Read CSS only at mount or during explicit skin edits, never on each tick.
 * @param {HTMLElement} root Control carrying the bevel properties.
 */
export function refreshBevel(root) {
  const template = root.ownerDocument.getElementById("gp-inner-bevel");
  if (!template) return;
  const css = getComputedStyle(root);
  const values = ["x", "y", "blur", "light", "dark"].map(key =>
    parseFloat(css.getPropertyValue("--gp-bevel-" + key)));
  let filter = root.querySelector("filter[data-gp-local]");
  if (!values.some(Number.isFinite)) {
    filter?.closest("svg")?.remove();
    root.style.removeProperty("--gp-inner-filter");
    return;
  }
  if (!filter) {
    // Keep the override inside the control so unloading a panel removes it.
    const svg = template.closest("svg")?.cloneNode(true);
    if (!(svg instanceof SVGSVGElement)) return;
    filter = svg.querySelector("filter");
    if (!filter) return;
    filter.id = "gp-local-bevel-" + ++nextFilterId;
    filter.setAttribute("data-gp-local", "");
    root.append(svg);
    root.style.setProperty("--gp-inner-filter", `url("#${filter.id}")`);
  }
  const [x, y, blur, light, dark] = values.map((value, i) =>
    (Number.isFinite(value) ? value : [1.2, 1.6, .4, 36, 48][i]) / 100);
  filter.querySelector("feGaussianBlur")?.setAttribute("stdDeviation", String(blur));
  filter.querySelectorAll("feOffset").forEach((offset, i) => {
    offset.setAttribute("dx", String(i ? -x : x));
    offset.setAttribute("dy", String(i ? -y : y));
  });
  filter.querySelectorAll("feFlood").forEach((flood, i) =>
    flood.setAttribute("flood-opacity", String(i ? dark : light)));
}
