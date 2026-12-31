/*
 * Panel Studio — Generic ``lamp`` primitive workbench controller.
 * Controls brightness and lighting effects on any pack specimen containing
 * ``[data-gp-type="lamp"]`` using standard ``--gp-*`` tokens.
 */

import {listen, requireEl} from "./helpers.js";

/**
 * Create a fresh controller instance for the ``lamp`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the lamp UI controls.
 */
export function createLampWorkbench() {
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
  /** @type {StudioContactHandle[]} */
  let lampHandles = [];

  /** @type {{ level: HTMLInputElement, percent: HTMLElement, text: HTMLInputElement, fill: HTMLInputElement, shape: HTMLInputElement, spill: HTMLInputElement } | null} */
  let inputs = null;

  /**
   * Apply brightness, effect toggles, and glow scaling sliders to mounted lamps.
   */
  function renderLamps() {
    if (!ctx || !inputs || !containerEl) return;
    const brightness = inputs.level.valueAsNumber / 100;
    inputs.percent.textContent = `${inputs.level.value}%`;

    for (const lamp of lampHandles) {
      lamp.setState({ lit: brightness });
      const el = lamp.el;
      // Standard --gp-* overrides work on every aircraft lamp skin.
      if (inputs.fill.checked) el.style.removeProperty("--gp-light-bg");
      else el.style.setProperty("--gp-light-bg", "transparent");

      if (inputs.text.checked) el.style.removeProperty("--gp-text-glow");
      else el.style.setProperty("--gp-text-glow", "none");

      if (inputs.shape.checked) el.style.removeProperty("--gp-shape-glow");
      else el.style.setProperty("--gp-shape-glow", "none");

      if (inputs.spill.checked) el.style.removeProperty("--gp-outer-glow");
      else el.style.setProperty("--gp-outer-glow", "none");
    }

    // Also update optional parameterized glow multipliers used by reference skins.
    const glowSliders = Array.from(ctx.panelEl.querySelectorAll("input[data-glow]"));
    for (const slider of glowSliders) {
      if (!(slider instanceof HTMLInputElement)) continue;
      const name = slider.dataset.glow;
      if (name) containerEl.style.setProperty(`--${name}`, String(slider.valueAsNumber / 100));
      if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
    }

    ctx.setTelemetry([
      { key: "--gp-lit", value: brightness.toFixed(2) },
      { key: "lamps", value: String(lampHandles.length) },
      { key: "fill", value: inputs.fill.checked ? "on" : "off" },
      { key: "text glow", value: inputs.text.checked ? "on" : "off" },
      { key: "symbol / outer", value: `${inputs.shape.checked ? "on" : "off"} / ${inputs.spill.checked ? "on" : "off"}`, wide: true },
    ]);
  }

  /**
   * Render the active lamp specimen and mount every ``[data-gp-type="lamp"]`` node.
   */
  function renderCurrent() {
    lampHandles = [];
    containerEl = null;
    if (!ctx) return;

    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for lamp."
          : "This pack has no lamp specimens yet.",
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

    for (const node of ctx.stage.queryAll('[data-gp-type="lamp"]', containerEl)) {
      if (!ctx.stage.isEl(node)) continue;
      lampHandles.push(ctx.stage.mountContact(node));
    }

    if (lampHandles.length === 0) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Template "${target.template}" must contain at least one element with data-gp-type="lamp".`,
      });
      ctx.setTelemetry([]);
      return;
    }
    renderLamps();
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
        level: requireEl("lamp-level", HTMLInputElement, p),
        percent: requireEl("lamp-percent", HTMLElement, p),
        text: requireEl("lamp-text", HTMLInputElement, p),
        fill: requireEl("lamp-fill", HTMLInputElement, p),
        shape: requireEl("lamp-shape", HTMLInputElement, p),
        spill: requireEl("lamp-spill", HTMLInputElement, p),
      };

      listen(inputs.level, "input", renderLamps, cleanups);
      for (const chk of [inputs.text, inputs.fill, inputs.shape, inputs.spill]) {
        listen(chk, "change", renderLamps, cleanups);
      }
      for (const slider of Array.from(p.querySelectorAll("input[data-glow]"))) {
        listen(slider, "input", renderLamps, cleanups);
      }
      for (const action of ["off", "on", "reset"]) {
        const btn = requireEl(`lamp-${action}`, HTMLButtonElement, p);
        listen(btn, "click", () => {
          if (!inputs || !ctx) return;
          inputs.level.value = action === "off" ? "0" : "100";
          if (action === "reset") {
            inputs.text.checked = true;
            inputs.fill.checked = true;
            inputs.shape.checked = true;
            inputs.spill.checked = true;
            for (const slider of Array.from(ctx.panelEl.querySelectorAll("input[data-glow]"))) {
              if (slider instanceof HTMLInputElement) slider.value = slider.defaultValue;
            }
          }
          renderLamps();
        }, cleanups);
      }

      renderCurrent();
    },

    setViewMode(context) {
      if (inContext === context) return;
      inContext = context;
      renderCurrent();
    },

    getCssTokens() {
      if (!inputs) return "";
      const lines = [`--gp-lit: ${(inputs.level.valueAsNumber / 100).toFixed(2)};`];
      if (!inputs.fill.checked) lines.push("--gp-light-bg: transparent;");
      if (!inputs.text.checked) lines.push("--gp-text-glow: none;");
      if (!inputs.shape.checked) lines.push("--gp-shape-glow: none;");
      if (!inputs.spill.checked) lines.push("--gp-outer-glow: none;");
      return lines.join("\n");
    },

    destroy() {
      for (const fn of cleanups) fn();
      cleanups = [];
      lampHandles = [];
      containerEl = null;
      inputs = null;
      ctx = null;
    },
  };
}
