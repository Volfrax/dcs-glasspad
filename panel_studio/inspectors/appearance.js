/*
 * Shared Inspector UI builders for Panel Studio:
 * - inspectLayerTree: universal DOM-backed layer & SVG visibility tree
 * - inspectDynamicLighting: universal .gp-bevel & .gp-cast-shadow section
 * - inspectMarkings: universal .gp-assembly / .gp-strip markings editor
 * - inspectProperties: collapsible CSS custom property group builder
 * - resetSharedInspectors: cleanly restores layer/lighting/marking edits
 */

import {listen, setOverride, toHexColor} from "./helpers.js";

/**
 * @typedef {[string, string, string, number?, number?, number?, string[]?]} AppearanceField
 * Label, CSS property, fallback, optional slider min/max/step, or select choices.
 */

/**
 * @typedef {{
 *   collapsible?: boolean,
 *   open?: boolean,
 *   refresh?: () => void,
 *   targetEl?: HTMLElement,
 *   overrideMap?: Map<string, string>,
 * }} InspectPropertiesOptions
 */

/**
 * @typedef {{
 *   origBevel: Element[],
 *   origShadow: Element[],
 *   bevelTargets: Element[],
 *   shadowTargets: Element[],
 * }} LightingSnapshot
 */

/**
 * @typedef {{
 *   origStyles: Map<HTMLElement, string>,
 *   origAlign: Map<HTMLElement, string | undefined>,
 *   origText: Map<HTMLElement, string | undefined>,
 *   overridesByStrip: Map<HTMLElement, Map<string, string>>,
 * }} MarkingsSnapshot
 */

/**
 * Extract a short display basename (including optional ``#fragment``) from an SVG/image URL.
 * @param {string | null} raw Raw ``src`` or ``href`` attribute value.
 * @returns {string} Short human-readable filename.
 */
function assetBasename(raw) {
  if (!raw) return "";
  const hashIdx = raw.indexOf("#");
  const hash = hashIdx >= 0 ? raw.slice(hashIdx) : "";
  const clean = hashIdx >= 0 ? raw.slice(0, hashIdx) : raw;
  const parts = clean.split("/");
  return (parts[parts.length - 1] || clean) + hash;
}

/**
 * Build a readable label and short tag badge for any DOM node inside a primitive.
 * @param {Element} node Element from the stage iframe realm.
 * @returns {{ label: string, tag: string }} Display label and monospace badge text.
 */
function describeLayerNode(node) {
  const tagName = node.tagName.toLowerCase();
  const cls = node.classList;

  if (tagName === "img") {
    return { label: assetBasename(node.getAttribute("src")) || "Image", tag: "img" };
  }
  if (tagName === "svg") {
    const use = node.querySelector("use");
    const href = use?.getAttribute("href") || use?.getAttribute("xlink:href") || null;
    return { label: assetBasename(href) || "Vector SVG", tag: "svg" };
  }
  if (tagName === "canvas") {
    return { label: "Canvas feed", tag: "canvas" };
  }

  /** @type {Array<[string, string]>} */
  const known = [
    ["gp-layer-bg", "Background"],
    ["gp-layer-face", "Cap face"],
    ["gp-layer-down", "Down override"],
    ["gp-layer-up", "Up override"],
    ["gp-layer-left", "Left override"],
    ["gp-layer-right", "Right override"],
    ["gp-half-a", "Upper / Left half"],
    ["gp-half-b", "Lower / Right half"],
    ["gp-layer-shaft", `Shaft (${node.getAttribute("data-gp-position") || "?"})`],
    ["gp-layer-rotor", "Rotor"],
    ["gp-layer-slider", "Slider"],
    ["gp-layer-drum", "Drum window"],
    ["gp-drum-strip", "Drum strip"],
    ["gp-drum-surface", "Painted surface"],
    ["gp-layer-indicator", "Position indicator"],
    ["gp-layer-media", "Media"],
    ["gp-layer-content", "Content"],
    ["gp-layer-markings", "Markings"],
    ["gp-layer-illuminated", "Illuminated"],
    ["gp-layer-overlay", "Overlay"],
    ["gp-strip", describeStripLabel(node)],
  ];
  for (const [className, label] of known) {
    if (cls.contains(className)) {
      return { label, tag: `.${className}` };
    }
  }

  const firstClass = Array.from(cls).find((c) => c !== "studio-hidden-layer" && c !== "show-bounds");
  if (firstClass) {
    return { label: firstClass, tag: tagName };
  }
  const text = (node.textContent || "").trim().replace(/\s+/g, " ");
  if (text && text.length <= 18) {
    return { label: text, tag: tagName };
  }
  return { label: tagName, tag: tagName };
}

/**
 * Produce a compact label for a ``.gp-strip`` sibling inside a ``.gp-assembly``.
 * @param {Element} strip Strip element.
 * @returns {string} Readable strip caption.
 */
function describeStripLabel(strip) {
  const cls = Array.from(strip.classList).find((c) => c !== "gp-strip" && c !== "studio-hidden-layer");
  const sample = (strip.textContent || "").trim().replace(/\s+/g, " ").slice(0, 18);
  const name = cls ? cls : "strip";
  return sample ? `${name} (${sample})` : name;
}

/**
 * Determine whether a child element is internal runtime scaffolding that should
 * not clutter the author's Layer Tree.
 * @param {Element} child Candidate DOM child.
 * @returns {boolean} True when the element should be skipped.
 */
function isInternalNode(child) {
  const tag = child.tagName.toLowerCase();
  if (tag === "template" || tag === "style" || tag === "script") return true;
  if (child.classList.contains("gp-line-ruler") || child.classList.contains("gp-connector")) return true;
  if (child.classList.contains("gp-cell")) return true;
  if (tag === "svg" && child.querySelector("filter[data-gp-local]")) return true;
  return false;
}

/**
 * Create a collapsible ``<details class="ctrl-group ctrl-fold">`` container.
 * @param {string} title Summary heading text.
 * @param {boolean} open Whether the section starts expanded.
 * @returns {{ details: HTMLDetailsElement, body: HTMLDivElement, summary: HTMLElement }} Built shell.
 */
export function createFoldSection(title, open) {
  const details = document.createElement("details");
  details.className = "ctrl-group ctrl-fold";
  details.open = open;

  const summary = document.createElement("summary");
  summary.className = "ctrl-fold-summary";
  const label = document.createElement("span");
  label.className = "ctrl-fold-title";
  label.textContent = title;
  summary.append(label);

  const body = document.createElement("div");
  body.className = "ctrl-fold-body";
  details.append(summary, body);
  return { details, body, summary };
}

/**
 * Render a universal DOM-backed Layer Tree for ``control`` (plus sibling
 * ``.gp-strip`` markings when inside a ``.gp-assembly``).
 * @param {HTMLElement} host Container where the Layers section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context with stage bridge.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectLayerTree(host, control, ctx, cleanups) {
  const { details, body, summary } = createFoldSection("Layers", true);

  // Layer bounds toggle sits directly in the Layers summary row.
  const boundsLabel = document.createElement("label");
  boundsLabel.className = "summary-toggle";
  const boundsInput = document.createElement("input");
  boundsInput.type = "checkbox";
  boundsInput.checked = control.el.classList.contains("show-bounds");
  boundsLabel.append(boundsInput, "Bounds");
  listen(boundsLabel, "click", (ev) => ev.stopPropagation(), cleanups);
  listen(boundsInput, "change", () => {
    control.el.classList.toggle("show-bounds", boundsInput.checked);
  }, cleanups);
  summary.append(boundsLabel);

  const tree = document.createElement("div");
  tree.className = "layer-tree";

  /**
   * Recursively render one layer node row (and collapsible children if present).
   * @param {Element} node Stage element to inspect.
   * @returns {HTMLElement} Tree node wrapper element.
   */
  function buildNode(node) {
    const visibleChildren = Array.from(node.children).filter((c) => !isInternalNode(c));
    const info = describeLayerNode(node);

    const row = document.createElement("div");
    row.className = "layer-row";

    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = !node.classList.contains("studio-hidden-layer");
    chk.title = `Toggle visibility of ${info.label}`;
    listen(chk, "click", (ev) => ev.stopPropagation(), cleanups);
    listen(chk, "change", () => {
      node.classList.toggle("studio-hidden-layer", !chk.checked);
      row.classList.toggle("is-hidden", !chk.checked);
    }, cleanups);
    row.classList.toggle("is-hidden", !chk.checked);

    const name = document.createElement("span");
    name.className = "layer-name";
    name.textContent = info.label;
    name.title = info.label;

    const badge = document.createElement("code");
    badge.className = "layer-tag";
    badge.textContent = info.tag;

    row.append(chk, name, badge);
    listen(row, "mouseenter", () => ctx.stage.setHoverElement(node), cleanups);
    listen(row, "mouseleave", () => ctx.stage.setHoverElement(null), cleanups);

    if (visibleChildren.length === 0) {
      const leaf = document.createElement("div");
      leaf.className = "layer-leaf";
      leaf.append(row);
      return leaf;
    }

    const group = document.createElement("details");
    group.className = "layer-branch";
    group.open = true;
    const grpSummary = document.createElement("summary");
    grpSummary.className = "layer-branch-summary";
    grpSummary.append(row);

    const childrenWrap = document.createElement("div");
    childrenWrap.className = "layer-children";
    for (const child of visibleChildren) {
      childrenWrap.append(buildNode(child));
    }
    group.append(grpSummary, childrenWrap);
    return group;
  }

  const rootChildren = Array.from(control.el.children).filter((c) => !isInternalNode(c));
  if (rootChildren.length === 0) {
    const empty = document.createElement("div");
    empty.className = "stage-hint";
    empty.textContent = "No child layers inside this control.";
    tree.append(empty);
  } else {
    for (const child of rootChildren) {
      tree.append(buildNode(child));
    }
  }

  // Include sibling .gp-strip markings when mounted inside a .gp-assembly.
  const assembly = control.el.parentElement;
  if (assembly && assembly.classList.contains("gp-assembly")) {
    const strips = Array.from(assembly.children).filter(
      (c) => c.classList.contains("gp-strip") && !isInternalNode(c)
    );
    if (strips.length > 0) {
      const grp = document.createElement("details");
      grp.className = "layer-branch";
      grp.open = true;
      const grpSummary = document.createElement("summary");
      grpSummary.className = "layer-branch-summary";
      const headerRow = document.createElement("div");
      headerRow.className = "layer-row";
      const headerChk = document.createElement("input");
      headerChk.type = "checkbox";
      headerChk.checked = strips.some((s) => !s.classList.contains("studio-hidden-layer"));
      listen(headerChk, "click", (ev) => ev.stopPropagation(), cleanups);
      listen(headerChk, "change", () => {
        for (const s of strips) s.classList.toggle("studio-hidden-layer", !headerChk.checked);
        for (const box of Array.from(childrenWrap.querySelectorAll('input[type="checkbox"]'))) {
          if (box instanceof HTMLInputElement) box.checked = headerChk.checked;
        }
      }, cleanups);
      const headerName = document.createElement("span");
      headerName.className = "layer-name";
      headerName.textContent = "Assembly markings";
      const headerTag = document.createElement("code");
      headerTag.className = "layer-tag";
      headerTag.textContent = ".gp-strip";
      headerRow.append(headerChk, headerName, headerTag);
      grpSummary.append(headerRow);

      const childrenWrap = document.createElement("div");
      childrenWrap.className = "layer-children";
      for (const s of strips) childrenWrap.append(buildNode(s));
      grp.append(grpSummary, childrenWrap);
      tree.append(grp);
    }
  }

  cleanups.push(() => ctx.stage.setHoverElement(null));
  body.append(tree);
  host.append(details);
}

/**
 * Snapshot original ``.gp-bevel`` and ``.gp-cast-shadow`` elements on first sight
 * so any primitive can preview dynamic lighting and cleanly revert on Reset.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @returns {LightingSnapshot} Snapshot of original and preview target elements.
 */
function ensureLightingSnapshot(control, ctx) {
  let snap = /** @type {LightingSnapshot | undefined} */ (control.runtime.lighting);
  if (snap) return snap;

  const origBevel = ctx.stage.queryAll(".gp-bevel", control.el);
  if (control.el.classList.contains("gp-bevel")) origBevel.unshift(control.el);
  const origShadow = ctx.stage.queryAll(".gp-cast-shadow", control.el);
  if (control.el.classList.contains("gp-cast-shadow")) origShadow.unshift(control.el);

  // Pick sensible default targets when a primitive hasn't opted in yet.
  const fallbackTargets = ctx.stage.queryAll(
    ":scope > .gp-layer-face, :scope > .gp-layer-rotor, :scope > .gp-layer-slider, :scope > .gp-layer-shaft, :scope > :is(.gp-half-a, .gp-half-b) > .gp-layer-face",
    control.el
  );
  const defaultTargets = fallbackTargets.length > 0 ? fallbackTargets : [control.el];

  snap = {
    origBevel,
    origShadow,
    bevelTargets: origBevel.length > 0 ? origBevel : defaultTargets,
    shadowTargets: origShadow.length > 0 ? origShadow : defaultTargets,
  };
  control.runtime.lighting = snap;
  return snap;
}

/**
 * Render the universal Dynamic Lighting (Inner Bevel & Cast Shadow) section
 * for EVERY primitive type.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectDynamicLighting(host, control, ctx, cleanups) {
  const snap = ensureLightingSnapshot(control, ctx);
  const startsActive = snap.origBevel.length > 0 || snap.origShadow.length > 0;
  const { details, body } = createFoldSection("Dynamic Lighting (Bevel & Shadow)", startsActive);

  const toggles = document.createElement("div");
  toggles.className = "checks-grid";

  const refreshLighting = () => {
    void ctx.stage.refreshLighting(control.el);
    if ("refreshEncoderSkin" in control.handle) {
      control.handle.refreshEncoderSkin();
    }
  };

  /**
   * @param {string} caption Checkbox label text.
   * @param {string} cls CSS class toggled on targets (``gp-bevel`` or ``gp-cast-shadow``).
   * @param {Element[]} targets Target elements receiving the class.
   */
  const addEffectToggle = (caption, cls, targets) => {
    const label = document.createElement("label");
    label.className = "toggle-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = targets.some((el) => el.classList.contains(cls));
    listen(input, "change", () => {
      for (const el of targets) el.classList.toggle(cls, input.checked);
      refreshLighting();
    }, cleanups);
    label.append(input, caption);
    toggles.append(label);
  };

  addEffectToggle("Inner bevel", "gp-bevel", snap.bevelTargets);
  addEffectToggle("Cast shadow", "gp-cast-shadow", snap.shadowTargets);
  body.append(toggles);

  if (!startsActive) {
    const hint = document.createElement("div");
    hint.className = "stage-hint";
    hint.textContent = "Previewing applies .gp-bevel / .gp-cast-shadow to this control's face/body.";
    body.append(hint);
  }

  inspectProperties(
    body,
    "Inner Bevel · percent",
    [
      ["Offset X", "--gp-bevel-x", "1.2", -8, 8, 0.1],
      ["Offset Y", "--gp-bevel-y", "1.6", -8, 8, 0.1],
      ["Softness", "--gp-bevel-blur", "0.4", 0, 5, 0.1],
      ["Highlight", "--gp-bevel-light", "36", 0, 100, 1],
      ["Shadow", "--gp-bevel-dark", "48", 0, 100, 1],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: false, refresh: refreshLighting }
  );

  inspectProperties(
    body,
    "Cast Shadow",
    [
      ["Offset X Y", "--gp-shadow-offset", "1cqmin 3cqmin"],
      ["Blur", "--gp-shadow-blur", "2cqmin", 0, 20, 0.25],
      ["Color + alpha", "--gp-shadow-color", "#000a"],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: false }
  );

  if (ctx.stage.query(".gp-raised", control.el)) {
    inspectProperties(
      body,
      "Raised Part Shadow",
      [
        ["Offset X Y", "--gp-raised-offset", "2cqmin 4cqmin"],
        ["Blur", "--gp-raised-blur", "2.5cqmin", 0, 20, 0.25],
        ["Color + alpha", "--gp-raised-color", "#030916d9"],
      ],
      control,
      ctx,
      cleanups,
      { collapsible: false }
    );
  }

  host.append(details);
}

/**
 * Render a universal Panel Markings inspector whenever ``control`` sits inside
 * a ``.gp-assembly`` with sibling ``.gp-strip`` elements.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectMarkings(host, control, ctx, cleanups) {
  const assembly = control.el.parentElement;
  if (!assembly || !assembly.classList.contains("gp-assembly")) return;
  const strips = Array.from(assembly.children).filter(
    (c) => c.classList.contains("gp-strip") && ctx.stage.isEl(c)
  ).map((c) => /** @type {HTMLElement} */ (c));
  if (strips.length === 0) return;

  let snap = /** @type {MarkingsSnapshot | undefined} */ (control.runtime.markings);
  if (!snap) {
    snap = {
      origStyles: new Map(),
      origAlign: new Map(),
      origText: new Map(),
      overridesByStrip: new Map(),
    };
    for (const s of strips) {
      snap.origStyles.set(s, s.style.cssText);
      snap.origAlign.set(s, s.dataset.gpAlign);
      snap.origText.set(s, s.dataset.gpText);
      snap.overridesByStrip.set(s, new Map());
    }
    control.runtime.markings = snap;
  }

  const { details, body } = createFoldSection("Panel Markings (.gp-strip)", false);

  const pickerRow = document.createElement("label");
  pickerRow.className = "ctrl-head";
  const pickerLabel = document.createElement("span");
  pickerLabel.textContent = "Strip";
  const picker = document.createElement("select");
  for (let i = 0; i < strips.length; i += 1) {
    const opt = document.createElement("option");
    opt.value = String(i);
    opt.textContent = describeStripLabel(strips[i]);
    picker.append(opt);
  }
  pickerRow.append(pickerLabel, picker);
  body.append(pickerRow);

  const fieldsHost = document.createElement("div");
  fieldsHost.className = "ctrl-stack";
  body.append(fieldsHost);

  /** @type {Array<() => void>} */
  let stripCleanups = [];
  const clearStripFields = () => {
    for (const fn of stripCleanups) fn();
    stripCleanups = [];
    fieldsHost.replaceChildren();
  };

  /** @param {number} idx Index into ``strips``. */
  const renderStrip = (idx) => {
    clearStripFields();
    const strip = strips[idx];
    if (!strip || !snap) return;

    const stripLabel = describeStripLabel(strip);
    let map = snap.overridesByStrip.get(strip);
    if (!map) {
      map = new Map();
      snap.overridesByStrip.set(strip, map);
    }

    // Mirror override map under label for Copy CSS.
    /** @type {Map<string, Map<string, string>>} */
    let exported = /** @type {Map<string, Map<string, string>> | undefined} */ (control.runtime.stripOverrides) || new Map();
    exported.set(stripLabel, map);
    control.runtime.stripOverrides = exported;

    // Alignment & text orientation dataset attributes.
    const alignRow = document.createElement("label");
    alignRow.className = "ctrl-head";
    const alignCap = document.createElement("span");
    alignCap.textContent = "Align";
    const alignTok = document.createElement("code");
    alignTok.className = "token-name";
    alignTok.textContent = "data-gp-align";
    alignCap.append(alignTok);
    const alignSel = document.createElement("select");
    for (const [val, text] of [["", "Default"], ["left", "Left"], ["center", "Center"], ["right", "Right"]]) {
      alignSel.add(new Option(text, val));
    }
    alignSel.value = strip.dataset.gpAlign || "";
    listen(alignSel, "change", () => {
      if (alignSel.value) strip.dataset.gpAlign = alignSel.value;
      else delete strip.dataset.gpAlign;
    }, stripCleanups);
    alignRow.append(alignCap, alignSel);

    const orientRow = document.createElement("label");
    orientRow.className = "ctrl-head";
    const orientCap = document.createElement("span");
    orientCap.textContent = "Text flow";
    const orientTok = document.createElement("code");
    orientTok.className = "token-name";
    orientTok.textContent = "data-gp-text";
    orientCap.append(orientTok);
    const orientSel = document.createElement("select");
    for (const [val, text] of [["", "Horizontal"], ["stacked", "Stacked"], ["cw", "Rotate CW"], ["ccw", "Rotate CCW"]]) {
      orientSel.add(new Option(text, val));
    }
    orientSel.value = strip.dataset.gpText || "";
    listen(orientSel, "change", () => {
      if (orientSel.value) strip.dataset.gpText = orientSel.value;
      else delete strip.dataset.gpText;
    }, stripCleanups);
    orientRow.append(orientCap, orientSel);

    fieldsHost.append(alignRow, orientRow);

    /** @type {AppearanceField[]} */
    const props = [
      ["Offset X", "--gp-x", "0%", -150, 150, 1],
      ["Offset Y", "--gp-y", "0%", -150, 150, 1],
      ["Connector line", "--gp-line", "0px", 0, 60, 0.5],
      ["Horizontal tail", "--gp-line-tail", "0px", 0, 40, 0.5],
      ["Line width", "--gp-line-width", "1cqmin", 0, 10, 0.25],
      ["Line color", "--gp-line-color", "currentColor"],
      ["Label gap", "--gp-gap", "0px", 0, 40, 0.5],
    ];
    if (strip.dataset.gpAxis === "radial") {
      props.push(["Mark radius", "--gp-radius-mark", "55cqmin", 10, 120, 1]);
    } else {
      props.push(["Direction", "--gp-direction", "90deg", 0, 360, 5]);
    }

    inspectProperties(fieldsHost, "Strip Position & Connectors", props, control, ctx, stripCleanups, {
      collapsible: false,
      targetEl: strip,
      overrideMap: map,
    });
  };

  listen(picker, "change", () => renderStrip(Number(picker.value) || 0), cleanups);
  cleanups.push(clearStripFields);
  renderStrip(0);
  host.append(details);
}

/**
 * Reset shared inspector state (Layer Tree visibility, bounds, Dynamic Lighting
 * preview classes, and sibling ``.gp-strip`` marking overrides).
 * @param {MountedStudioControl} control Control being reset.
 * @param {InspectorContext} ctx Inspector context.
 */
export function resetSharedInspectors(control, ctx) {
  control.el.classList.remove("show-bounds", "studio-hidden-layer");
  for (const node of ctx.stage.queryAll(".studio-hidden-layer", control.el)) {
    node.classList.remove("studio-hidden-layer");
  }

  const lightSnap = /** @type {LightingSnapshot | undefined} */ (control.runtime.lighting);
  if (lightSnap) {
    const origBevelSet = new Set(lightSnap.origBevel);
    const origShadowSet = new Set(lightSnap.origShadow);
    for (const el of lightSnap.bevelTargets) el.classList.toggle("gp-bevel", origBevelSet.has(el));
    for (const el of lightSnap.shadowTargets) el.classList.toggle("gp-cast-shadow", origShadowSet.has(el));
    void ctx.stage.refreshLighting(control.el);
  }

  const markSnap = /** @type {MarkingsSnapshot | undefined} */ (control.runtime.markings);
  if (markSnap) {
    for (const [strip, origCss] of markSnap.origStyles.entries()) {
      strip.style.cssText = origCss;
      strip.classList.remove("studio-hidden-layer");
      const origAlign = markSnap.origAlign.get(strip);
      if (origAlign === undefined) delete strip.dataset.gpAlign;
      else strip.dataset.gpAlign = origAlign;
      const origText = markSnap.origText.get(strip);
      if (origText === undefined) delete strip.dataset.gpText;
      else strip.dataset.gpText = origText;
    }
    markSnap.overridesByStrip.clear();
    control.runtime.stripOverrides = undefined;
  }

  ctx.stage.setHoverElement(null);
}

/**
 * Populate a CSS editing group from computed skin values. Preserves authored
 * units, supports sliders, selects, colors, and free-text expressions.
 * @param {HTMLElement} host Inspector settings area.
 * @param {string} title Group heading.
 * @param {AppearanceField[]} fields CSS properties to expose.
 * @param {MountedStudioControl} control Selected primitive.
 * @param {InspectorContext} ctx Inspector and stage bridge.
 * @param {Array<() => void>} cleanups Listener disposers.
 * @param {InspectPropertiesOptions} [opts] Optional collapsible/target settings.
 */
export function inspectProperties(host, title, fields, control, ctx, cleanups, opts = {}) {
  const { collapsible = true, open = false, refresh, targetEl, overrideMap } = opts;
  const target = targetEl || control.el;
  const css = ctx.stage.getComputedStyle(target);

  /** @type {HTMLElement} */
  let container;
  /** @type {HTMLElement} */
  let rootEl;
  if (collapsible) {
    const fold = createFoldSection(title, open);
    rootEl = fold.details;
    container = fold.body;
  } else {
    const group = document.createElement("div");
    group.className = "ctrl-sub";
    const heading = document.createElement("h4");
    heading.className = "ctrl-subtitle";
    heading.textContent = title;
    group.append(heading);
    rootEl = group;
    container = group;
  }

  for (const [label, prop, fallback, min, max, step, choices] of fields) {
    const initial = css.getPropertyValue(prop).trim() || fallback;
    const row = document.createElement("label");
    const caption = document.createElement("span");
    const token = document.createElement("code");
    token.className = "token-name";
    token.textContent = prop;
    caption.append(label, token);

    /** @param {string} value CSS property value to apply. */
    const writeProp = (value) => {
      if (targetEl && targetEl !== control.el) {
        targetEl.style.setProperty(prop, value);
        overrideMap?.set(prop, value);
      } else {
        setOverride(control, prop, value);
      }
      refresh?.();
    };

    if (choices && choices.length > 0) {
      row.className = "ctrl-head token-row";
      const select = document.createElement("select");
      for (const ch of choices) select.add(new Option(ch, ch));
      if (!choices.includes(initial)) select.add(new Option(initial, initial));
      select.value = initial;
      listen(select, "change", () => writeProp(select.value), cleanups);
      row.append(caption, select);
      container.append(row);
      continue;
    }

    const input = document.createElement("input");
    input.name = prop;
    row.className = "ctrl-head token-row";
    row.append(caption, input);

    const number = initial.match(/^(-?(?:\d*\.)?\d+)([a-z%]*)$/i);
    const output = document.createElement("code");
    let unit = "";
    if (number && min !== undefined && max !== undefined) {
      row.className = "slider-row";
      unit = number[2];
      input.type = "range";
      input.min = String(Math.min(min, Number(number[1])));
      input.max = String(Math.max(max, Number(number[1])));
      input.step = String(step ?? 1);
      input.value = number[1];
      output.textContent = initial;
      row.append(output);
    } else if (/^#[a-f0-9]{6}$/i.test(fallback) && toHexColor(initial, "")) {
      input.type = "color";
      input.value = toHexColor(initial, fallback);
    } else {
      input.type = "text";
      input.value = initial;
    }

    listen(input, "input", () => {
      const value = input.value.trim() + unit;
      if (!value) return;
      output.textContent = value;
      writeProp(value);
    }, cleanups);
    container.append(row);
  }

  host.append(rootEl);
}

/**
 * Render a compact collapsible section for HTML ``data-gp-*`` behavior attributes.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {string} title Section title.
 * @param {Array<{ attr: string, label: string, description?: string, live?: boolean }>} attrs Attribute specs.
 * @param {MountedStudioControl} control Selected control record.
 * @param {Array<() => void>} cleanups Disposer list.
 */
export function inspectBooleanAttrs(host, title, attrs, control, cleanups) {
  const { details, body } = createFoldSection(title, false);
  for (const spec of attrs) {
    const label = document.createElement("label");
    label.className = "toggle-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    const dsKey = spec.attr.replace(/^data-/, "").replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
    input.checked = control.el.dataset[dsKey] === "true";
    input.disabled = spec.live === false;
    listen(input, "change", () => {
      if (input.checked) control.el.dataset[dsKey] = "true";
      else delete control.el.dataset[dsKey];
    }, cleanups);
    const textWrap = document.createElement("span");
    textWrap.textContent = spec.label + " ";
    const code = document.createElement("code");
    code.className = "token-name";
    code.textContent = spec.attr;
    textWrap.append(code);
    label.append(input, textWrap);
    body.append(label);
  }
  host.append(details);
}
