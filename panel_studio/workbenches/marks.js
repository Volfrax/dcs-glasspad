/*
 * Panel Studio — Generic ``marks`` (selector & marking geometry) workbench.
 * Mounts every ``[data-gp-type="selector"]`` and lets developers inspect
 * label gaps, connecting lines, and touch bounds on any aircraft skin.
 */

import {listen, requireEl} from "./helpers.js";

/**
 * Create a fresh controller instance for the ``marks`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the marks UI controls.
 */
export function createMarksWorkbench() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {StudioContext | null} */
  let ctx = null;
  /** @type {StudioSpecimenSpec | null} */
  let activeSpec = null;
  /** @type {StudioSpecimenSpec | null} */
  let contextSpec = null;
  /** @type {boolean} */
  let inContext = false;
  /** @type {HTMLElement | null} */
  let containerEl = null;
  /** @type {boolean} */
  let usesGapScale = false;
  /** @type {boolean} */
  let gapTouched = false;
  /** @type {number} */
  let selectorCount = 0;

  /** @type {{ gap: HTMLInputElement, gapValue: HTMLElement, lines: HTMLInputElement, bounds: HTMLInputElement } | null} */
  let inputs = null;

  /**
   * Apply gap, connecting-line visibility, and touch-area outline settings.
   */
  function applySettings() {
    if (!ctx || !inputs || !containerEl) return;
    const gapVal = inputs.gap.value;
    inputs.gapValue.textContent = `${gapVal}%`;
    containerEl.style.setProperty("--gap-scale", gapVal);

    const linkedStrips = ctx.stage.queryAll("[data-gp-linked]", containerEl);
    for (const node of linkedStrips) {
      if (!ctx.stage.isEl(node)) continue;
      // Directly adjust --gp-gap on skins that don't opt into data-gp-gap-scale="true".
      if (!usesGapScale && gapTouched) {
        node.style.setProperty("--gp-gap", `${gapVal}cqmin`);
      } else if (!usesGapScale && !gapTouched) {
        node.style.removeProperty("--gp-gap");
      }
      if (inputs.lines.checked) {
        node.style.removeProperty("--gp-line");
      } else {
        node.style.setProperty("--gp-line", "0px");
      }
    }

    for (const node of ctx.stage.queryAll("[data-gp-type]", containerEl)) {
      if (!ctx.stage.isEl(node)) continue;
      node.classList.toggle("show-bounds", inputs.bounds.checked);
    }

    ctx.setTelemetry([
      { key: "selectors", value: String(selectorCount) },
      { key: "gap", value: `${gapVal}%` },
      { key: "lines", value: inputs.lines.checked ? "shown" : "hidden" },
      { key: "bounds", value: inputs.bounds.checked ? "shown" : "hidden", wide: true },
    ]);
  }

  /**
   * Render the active marks specimen and mount all selector controls inside it.
   */
  function renderCurrent() {
    containerEl = null;
    selectorCount = 0;
    usesGapScale = false;
    gapTouched = false;
    if (!ctx) return;

    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for marks."
          : "This pack has no selector/marks specimens yet.",
      });
      ctx.setTelemetry([]);
      return;
    }

    const html = ctx.pack.templates.get(target.template);
    if (!html) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Missing template "${target.template}" for specimen "${target.id}".`,
      });
      ctx.setTelemetry([]);
      return;
    }

    containerEl = ctx.stage.renderFragment(html, {
      mode: inContext ? "context" : "hero",
      sizing: target.sizing || "fill",
    });

    usesGapScale = Boolean(ctx.stage.query('[data-gp-gap-scale="true"]', containerEl));

    for (const node of ctx.stage.queryAll('[data-gp-type="selector"]', containerEl)) {
      if (!ctx.stage.isEl(node)) continue;
      selectorCount += 1;
      const handle = ctx.stage.mountContact(node, {
        onSelect(index) {
          if (typeof index === "number") handle.setState({ index });
        },
      });
      const count = Number(node.dataset.gpCount || "2");
      handle.setState({ index: count > 1 ? 1 : 0 });
    }

    applySettings();
  }

  return {
    activate(specimens, nextContextSpec, nextCtx) {
      this.destroy();
      ctx = nextCtx;
      activeSpec = specimens[0] || null;
      contextSpec = nextContextSpec;
      inContext = false;

      const p = ctx.panelEl;
      inputs = {
        gap: requireEl("mark-gap", HTMLInputElement, p),
        gapValue: requireEl("gap-value", HTMLElement, p),
        lines: requireEl("mark-lines", HTMLInputElement, p),
        bounds: requireEl("mark-bounds", HTMLInputElement, p),
      };

      listen(inputs.gap, "input", () => {
        gapTouched = true;
        applySettings();
      }, cleanups);
      listen(inputs.lines, "change", applySettings, cleanups);
      listen(inputs.bounds, "change", applySettings, cleanups);

      renderCurrent();
    },

    setViewMode(context) {
      if (inContext === context) return;
      inContext = context;
      renderCurrent();
    },

    getCssTokens() {
      if (!inputs) return "";
      const lines = [`--gp-gap: ${inputs.gap.value}cqmin;`];
      if (!inputs.lines.checked) lines.push("--gp-line: 0px;");
      return lines.join("\n");
    },

    destroy() {
      for (const fn of cleanups) fn();
      cleanups = [];
      containerEl = null;
      inputs = null;
      ctx = null;
    },
  };
}
