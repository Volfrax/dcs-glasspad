import {clearOverrides, formatOverrides, listen, requireEl} from "./helpers.js";
import {inspectLayers, inspectProperties} from "./appearance.js";

/** @returns {PrimitiveInspector} Inspect signed clicks without assigning an aircraft value. */
export function createEncoderInspector() {
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {WeakMap<MountedStudioControl, number>} */
  const totals = new WeakMap();
  /** @type {WeakMap<MountedStudioControl, Map<string, Element[]>>} */
  const effects = new WeakMap();
  /** @type {WeakMap<MountedStudioControl, string>} Preserve author inline CSS tokens on reset. */
  const originals = new WeakMap();

  /**
   * @param {MountedStudioControl} control Encoder whose events are counted.
   * @param {InspectorContext} ctx Current sidebar and telemetry strip.
   */
  function report(control, ctx) {
    const total = String(totals.get(control) ?? 0);
    requireEl("encoder-clicks", HTMLElement, ctx.panelEl).textContent = total;
    ctx.setTelemetry([
      {key: "control", value: control.id},
      {key: "net clicks", value: total},
      {key: "motion", value: control.el.dataset.gpDragging ? "dragging" :
        "isMoving" in control.handle && control.handle.isMoving() ? "coasting" : "stopped"},
    ]);
  }

  return {
    mountControl(control, ctx) {
      originals.set(control, control.el.style.cssText);
      effects.set(control, new Map(["gp-bevel", "gp-cast-shadow"].map(name =>
        [name, ctx.stage.queryAll("." + name, control.el)])));
      /** Update only the selected encoder while another one can still coast. */
      const refresh = () => { if (active === control) report(control, ctx); };
      control.handle = ctx.stage.mount(control.el, {
        onDelta(motion) {
          if ("count" in motion) totals.set(control, (totals.get(control) ?? 0) + motion.count);
          refresh();
        },
        onInteractStart: refresh,
        onInteractStop: refresh,
      });
    },
    select(control, ctx) {
      this.unselect();
      active = control;
      const root = control.el;
      const settings = requireEl("encoder-settings", HTMLElement, ctx.panelEl);
      settings.replaceChildren();
      inspectLayers(requireEl("encoder-layers", HTMLElement, ctx.panelEl), root, cleanups);
      /** Refresh the SVG only for changes that cannot be expressed directly in CSS. */
      const repaint = () => {
        if ("isMoving" in control.handle) control.handle.refreshEncoderSkin();
      };
      /**
       * @param {string} title Inspector group name.
       * @param {import("./appearance.js").AppearanceField[]} fields Editable root properties.
       * @param {boolean} [vector] Whether to update the SVG definition or rotation.
       */
      const group = (title, fields, vector = false) =>
        inspectProperties(settings, title, fields, control, ctx, cleanups, vector ? repaint : undefined);
      if (root.dataset.gpVariant !== "linear") {
        group("Rotary movement", [
          ["Degrees per click", "--gp-click-degrees", root.dataset.gpDegrees || "12", 1, 90, .5],
        ], true);
      }
      if (root.querySelector(".gp-layer-drum")) {
        group("Drum shape", [
          ["Side clearance", "--gp-drum-side", "3%", 0, 30, .5],
          ["End clearance", "--gp-drum-end", "1%", 0, 25, .5],
          ["End narrowing", "--gp-drum-taper", "10%", 0, 50],
          ["Curve length", "--gp-drum-curve", "21%", 0, 50],
        ]);
      }
      if (root.querySelector(".gp-drum-strip")) {
        group("Artwork movement", [
          ["Repeat length", "--gp-drum-period", "12cqmax", 1, 100, .1],
          ["Travel per click", "--gp-drum-step", "2.4cqmax", .1, 50, .1],
        ]);
      }
      if (effects.get(control)?.get("gp-bevel")?.length) {
        group("Inner bevel · percent", [
          ["Offset X", "--gp-bevel-x", "1.2", -8, 8, .1],
          ["Offset Y", "--gp-bevel-y", "1.6", -8, 8, .1],
          ["Softness", "--gp-bevel-blur", "0.4", 0, 5, .1],
          ["Highlight", "--gp-bevel-light", "36", 0, 100],
          ["Shadow", "--gp-bevel-dark", "48", 0, 100],
        ], true);
      }
      if (effects.get(control)?.get("gp-cast-shadow")?.length) {
        group("Cast shadow", [
          ["Offset X Y", "--gp-shadow-offset", "1cqmin 3cqmin"],
          ["Blur", "--gp-shadow-blur", "2cqmin", 0, 20, .25],
          ["Color + alpha", "--gp-shadow-color", "#000a"],
        ]);
        if (root.querySelector(".gp-raised")) group("Raised part shadow", [
          ["Offset X Y", "--gp-raised-offset", "2cqmin 4cqmin"],
          ["Blur", "--gp-raised-blur", "2.5cqmin", 0, 20, .25],
          ["Color + alpha", "--gp-raised-color", "#030916d9"],
        ]);
      }
      for (const [id, name] of [["encoder-bevel", "gp-bevel"], ["encoder-shadow", "gp-cast-shadow"]]) {
        const checkbox = requireEl(id, HTMLInputElement, ctx.panelEl);
        const parts = effects.get(control)?.get(name) ?? [];
        checkbox.disabled = !parts.length;
        checkbox.checked = parts.some(part => part.classList.contains(name));
        listen(checkbox, "change", () => {
          for (const part of parts) part.classList.toggle(name, checkbox.checked);
        }, cleanups);
      }
      report(control, ctx);
    },
    resetControl(control, ctx) {
      const original = document.createElement("div").style;
      original.cssText = originals.get(control) || "";
      const edited = [...control.overrides.keys()];
      clearOverrides(control);
      for (const key of edited) {
        if (original.getPropertyValue(key)) control.el.style.setProperty(key, original.getPropertyValue(key), original.getPropertyPriority(key));
      }
      control.el.classList.remove("show-bounds");
      for (const layer of control.el.querySelectorAll(".studio-hidden-layer")) layer.classList.remove("studio-hidden-layer");
      if ("isMoving" in control.handle) {
        control.handle.stopEncoder(true);
        control.handle.refreshEncoderSkin();
      }
      totals.set(control, 0);
      effects.get(control)?.forEach((parts, name) => {
        for (const part of parts) part.classList.add(name);
      });
      if (active === control) this.select(control, ctx);
    },
    unselect() {
      for (const dispose of cleanups.splice(0)) dispose();
      active = null;
    },
    disposeControl(control) {
      if ("isMoving" in control.handle) control.handle.stopEncoder();
    },
    getCssTokens(control) { return formatOverrides(control); },
  };
}
