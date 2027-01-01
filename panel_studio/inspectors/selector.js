/*
 * Panel Studio — Non-destructive ``selector`` primitive inspector.
 */

import {
  clearOverrides,
  formatOverrides,
  listen,
  parseCssNumber,
  requireEl,
  restoreDataset,
  setOverride,
} from "./helpers.js";

/**
 * Retrieve or initialize selector runtime state.
 * @param {MountedStudioControl} control Selector control record.
 * @returns {{ index: number, tail: number | null }} Mutable selector state.
 */
function getRuntime(control) {
  let rt = /** @type {{ index: number, tail: number | null } | undefined} */ (control.runtime.selector);
  if (!rt) {
    const count = Number(control.el.dataset.gpCount || "2");
    rt = { index: Math.floor(count / 2), tail: null };
    control.runtime.selector = rt;
  }
  return rt;
}

/**
 * Find the linked radial ``.gp-strip`` belonging to a selector's assembly.
 * @param {MountedStudioControl} control Selector control.
 * @param {InspectorContext} ctx Inspector context.
 * @returns {HTMLElement[]} Linked radial strip elements.
 */
function findRadialStrips(control, ctx) {
  const assembly = control.el.closest(".gp-assembly");
  if (!assembly) return [];
  return ctx.stage
    .queryAll(".gp-strip[data-gp-linked]", assembly)
    .filter((node) => ctx.stage.isEl(node) && node.dataset.gpAxis === "radial")
    .map((node) => /** @type {HTMLElement} */ (node));
}

/**
 * Create the reusable ``selector`` inspector controller.
 * @returns {PrimitiveInspector} Selector inspector instance.
 */
export function createSelectorInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {InspectorContext | null} */
  let activeCtx = null;

  /**
   * Push selector telemetry readout.
   * @param {MountedStudioControl} control Selector control.
   * @param {InspectorContext} ctx Inspector context.
   */
  function emitTelemetry(control, ctx) {
    const count = Number(control.el.dataset.gpCount || "2");
    const rt = getRuntime(control);
    ctx.setTelemetry([
      { key: "control", value: control.id },
      { key: "position", value: `${rt.index + 1} / ${count}` },
      { key: "variant", value: control.el.dataset.gpVariant || "linear" },
    ]);
  }

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el, {
        onSelect(index) {
          if (typeof index !== "number") return;
          rt.index = index;
          handle.setState({ index });
          if (active === control && activeCtx) {
            const sld = activeCtx.panelEl.querySelector("#selector-pos-slider");
            const val = activeCtx.panelEl.querySelector("#selector-pos-value");
            if (sld instanceof HTMLInputElement) sld.value = String(index + 1);
            if (val) val.textContent = String(index + 1);
            emitTelemetry(control, activeCtx);
          }
        },
      });
      control.handle = handle;
      handle.setState({ index: rt.index });
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      activeCtx = ctx;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      const count = Number(control.el.dataset.gpCount || "2");

      const posWrap = requireEl("selector-positions", HTMLElement, p);
      posWrap.replaceChildren();
      const row = document.createElement("label");
      row.className = "slider-row";
      const label = document.createElement("span");
      label.textContent = control.label;
      const slider = document.createElement("input");
      slider.id = "selector-pos-slider";
      slider.type = "range";
      slider.min = "1";
      slider.max = String(count);
      slider.value = String(rt.index + 1);
      const valCode = document.createElement("code");
      valCode.id = "selector-pos-value";
      valCode.textContent = String(rt.index + 1);
      row.append(label, slider, valCode);
      posWrap.append(row);

      listen(slider, "input", () => {
        const nextIdx = slider.valueAsNumber - 1;
        rt.index = nextIdx;
        valCode.textContent = String(nextIdx + 1);
        handle.setState({ index: nextIdx });
        emitTelemetry(control, ctx);
      }, cleanups);

      const tail = requireEl("selector-tail", HTMLInputElement, p);
      const tailValue = requireEl("selector-tail-value", HTMLElement, p);
      const radialStrips = findRadialStrips(control, ctx);
      tail.disabled = radialStrips.length === 0;
      if (radialStrips.length > 0) {
        const css = ctx.stage.getComputedStyle(radialStrips[0]);
        const currentTail = rt.tail ?? parseCssNumber(css.getPropertyValue("--gp-line-tail"), 12);
        tail.value = String(currentTail);
        tailValue.textContent = `${currentTail}%`;
        listen(tail, "input", () => {
          rt.tail = tail.valueAsNumber;
          tailValue.textContent = `${tail.value}%`;
          for (const strip of radialStrips) {
            strip.style.setProperty("--gp-line-tail", `${tail.value}cqmin`);
          }
          control.overrides.set("--gp-line-tail", `${tail.value}cqmin`);
        }, cleanups);
      } else {
        tailValue.textContent = "—";
      }

      for (const [id, effect] of [["selector-bevel", "gp-bevel"], ["selector-shadow", "gp-cast-shadow"]]) {
        const toggle = requireEl(id, HTMLInputElement, p);
        const origKey = `orig_${effect}`;
        let parts = /** @type {Element[] | undefined} */ (control.runtime[origKey]);
        if (!parts) {
          parts = ctx.stage.queryAll(`.${effect}`, control.el);
          control.runtime[origKey] = parts;
        }
        toggle.disabled = parts.length === 0;
        toggle.checked = parts.length > 0 && parts.every((el) => el.classList.contains(effect));
        listen(toggle, "change", () => {
          for (const part of parts || []) part.classList.toggle(effect, toggle.checked);
        }, cleanups);
      }

      emitTelemetry(control, ctx);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      for (const strip of findRadialStrips(control, ctx)) {
        strip.style.removeProperty("--gp-line-tail");
      }
      for (const effect of ["gp-bevel", "gp-cast-shadow"]) {
        const parts = /** @type {Element[] | undefined} */ (control.runtime[`orig_${effect}`]);
        if (parts) {
          for (const part of parts) part.classList.add(effect);
        }
      }
      restoreDataset(control);
      const count = Number(control.el.dataset.gpCount || "2");
      const rt = getRuntime(control);
      rt.index = Math.floor(count / 2);
      rt.tail = null;
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ index: rt.index });
      if (active === control) this.select(control, ctx);
    },

    getCssTokens(control) {
      return formatOverrides(control);
    },

    unselect() {
      for (const fn of cleanups) fn();
      cleanups = [];
      active = null;
      activeCtx = null;
    },

    disposeControl() {
      // No timers or external resources held per selector.
    },
  };
}
