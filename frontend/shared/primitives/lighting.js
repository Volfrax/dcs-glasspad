/** Documents currently fetching their shared filter definition. */
const loading = new WeakSet();

/**
 * Install the bevel in the control's document so WebKit can resolve a local
 * fragment. Studio renders inside an iframe with its own document and IDs.
 * @param {HTMLElement} root Mounted control that may contain beveled parts.
 * @returns {Promise<void>} Resolves without blocking control input or shadows.
 */
export async function prepareLighting(root) {
  const doc = root.ownerDocument;
  if (doc.documentElement.hasAttribute("data-gp-bevel-ready") || loading.has(doc)) return;
  if (!root.matches(".gp-bevel") && !root.querySelector(".gp-bevel")) return;
  loading.add(doc);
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
  } finally {
    loading.delete(doc);
  }
}
