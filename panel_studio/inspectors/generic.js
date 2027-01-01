/*
 * Panel Studio — Fallback inspector for primitive types without a dedicated
 * sidebar panel yet (e.g. hat_4, scroll_wheel, continuous_dial, gauge_*,
 * static_artwork). Automatically gets universal Layer Tree, Dynamic Lighting,
 * and Panel Markings from workbench.js.
 */

import {clearOverrides, formatOverrides, listen, requireEl} from "./helpers.js";

/**
 * Create the generic fallback inspector.
 * @returns {PrimitiveInspector} Fallback inspector instance.
 */
export function createGenericInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;

  return {
    mountControl(control, ctx) {
      control.handle = ctx.stage.mount(control.el);
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      const p = ctx.panelEl;
      const desc = requireEl("generic-desc", HTMLElement, p);
      const gaugeWrap = requireEl("generic-gauge-wrap", HTMLElement, p);
      const gaugeSlider = requireEl("generic-gauge-value", HTMLInputElement, p);
      const gaugeCode = requireEl("generic-gauge-code", HTMLElement, p);

      desc.textContent = `Mounted "${control.id}" (${control.type}). Use Layers, Dynamic Lighting, and Panel Markings below to inspect its structure and styling.`;

      const isGauge = control.type === "gauge_radial" || control.type === "gauge_linear";
      gaugeWrap.classList.toggle("hidden", !isGauge);
      if (isGauge) {
        const cur = Number(control.el.style.getPropertyValue("--gp-value") || "0.5");
        gaugeSlider.value = String(cur);
        gaugeCode.textContent = cur.toFixed(2);
        listen(gaugeSlider, "input", () => {
          const v = gaugeSlider.valueAsNumber;
          gaugeCode.textContent = v.toFixed(2);
          if (!("isMoving" in control.handle)) control.handle.setState({ value: v });
        }, cleanups);
      }

      ctx.setTelemetry([
        { key: "control", value: control.id },
        { key: "data-gp-type", value: control.type },
        { key: "data-gp-state", value: control.el.dataset.gpState || "—", wide: true },
      ]);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      if (active === control) this.select(control, ctx);
    },

    getCssTokens(control) {
      return formatOverrides(control);
    },

    unselect() {
      for (const fn of cleanups) fn();
      cleanups = [];
      active = null;
    },

    disposeControl() {
      // No external resources held.
    },
  };
}
