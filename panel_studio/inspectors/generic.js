/*
 * Panel Studio — Fallback inspector for primitive types without a dedicated
 * sidebar panel yet (e.g. hat_4, scroll_wheel, continuous_dial, gauge_*,
 * static_artwork). Safely mounts them and lets authors inspect bounds/state.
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
      const chkBounds = requireEl("generic-bounds", HTMLInputElement, p);

      desc.textContent = `Mounted "${control.id}" (${control.type}). Dedicated visual sliders for this primitive type are not added yet; use Show bounds and browser DevTools to inspect.`;
      chkBounds.checked = control.el.classList.contains("show-bounds");
      listen(chkBounds, "change", () => {
        control.el.classList.toggle("show-bounds", chkBounds.checked);
      }, cleanups);

      ctx.setTelemetry([
        { key: "control", value: control.id },
        { key: "data-gp-type", value: control.type },
        { key: "data-gp-state", value: control.el.dataset.gpState || "—", wide: true },
      ]);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      control.el.classList.remove("show-bounds");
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
