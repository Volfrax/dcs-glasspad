import {clearOverrides, formatOverrides, listen, requireEl} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/** @returns {PrimitiveInspector} Inspect bounded values and the artwork driven by them. */
export function createDialInspector() {
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;

  /**
   * @param {MountedStudioControl} control Selected dial.
   * @param {InspectorContext} ctx Studio sidebar and telemetry.
   */
  function report(control, ctx) {
    const dial = control.handle;
    if (active !== control || !("isMoving" in dial)) return;
    const value = dial.boundedValue;
    requireEl("dial-value", HTMLInputElement, ctx.panelEl).value = String(value);
    requireEl("dial-reading", HTMLElement, ctx.panelEl).textContent = String(Number(value.toFixed(4)));
    ctx.setTelemetry([
      {key: "control", value: control.id},
      {key: "travel", value: ((value - dial.minVal) * 100 / (dial.maxVal - dial.minVal)).toFixed(1) + "%"},
      {key: "motion", value: dial.dragging ? "dragging" : dial.isMoving() ? "coasting" : "stopped"},
    ]);
  }

  return {
    mountControl(control, ctx) {
      /** Mirror gesture updates without sending them back to the control. */
      const update = () => report(control, ctx);
      control.handle = ctx.stage.mount(control.el, {
        onLocalValue: update, onInteractStart: update, onInteractStop: update,
      });
      if ("isMoving" in control.handle) {
        const dial = control.handle;
        dial.setState({value: (dial.minVal + dial.maxVal) / 2});
      }
    },
    select(control, ctx) {
      this.unselect();
      const dial = control.handle;
      if (!("isMoving" in dial)) return;
      active = control;
      const root = control.el;
      const value = requireEl("dial-value", HTMLInputElement, ctx.panelEl);
      value.min = String(dial.minVal);
      value.max = String(dial.maxVal);
      requireEl("dial-limits", HTMLElement, ctx.panelEl).textContent = value.min + " … " + value.max;
      listen(value, "input", () => dial.setLocalBoundedValue(value.valueAsNumber), cleanups);
      const host = requireEl("dial-settings", HTMLElement, ctx.panelEl);
      host.replaceChildren();
      /**
       * @param {string} title Settings heading.
       * @param {import("./appearance.js").AppearanceField[]} fields Properties on this dial.
       */
      const group = (title, fields) => inspectProperties(host, title, fields, control, ctx, cleanups,
        {open: true, refresh: () => dial.refreshDialSkin()});
      const d = root.dataset;
      if (dial.rotary) {
        group("Rotation · degrees", [
          ["Start", "--gp-dial-start", d.gpStart ?? "-135", -360, 360],
          ["Sweep", "--gp-dial-sweep", d.gpSweep ?? "270", -360, 360],
        ]);
      } else {
        group("Travel · percent of window", [
          ["Full range travel", "--gp-surface-travel", d.gpSurfaceTravel ?? "100", 1, 500],
          ["Margin per end", "--gp-dial-margin", d.gpMargin ?? "0", 0, 50, .5],
        ]);
        if (root.querySelector(".gp-layer-drum")) group("Drum shape", [
          ["Side clearance", "--gp-drum-side", "3%", 0, 30, .5],
          ["End clearance", "--gp-drum-end", "1%", 0, 25, .5],
          ["End narrowing", "--gp-drum-taper", "10%", 0, 50],
          ["Curve length", "--gp-drum-curve", "21%", 0, 50],
        ]);
        if (root.querySelector(".gp-drum-strip")) group("Repeating artwork", [
          ["Repeat length", "--gp-drum-period", "12cqmax", 1, 100, .1],
        ]);
      }
      report(control, ctx);
    },
    resetControl(control, ctx) {
      clearOverrides(control);
      const dial = control.handle;
      if ("isMoving" in dial) {
        dial.stopDial();
        dial.refreshDialSkin();
        dial.setLocalBoundedValue((dial.minVal + dial.maxVal) / 2);
      }
      if (active === control) this.select(control, ctx);
    },
    unselect() {
      for (const fn of cleanups.splice(0)) fn();
      active = null;
    },
    disposeControl(control) {
      if ("isMoving" in control.handle) control.handle.disposeDial();
    },
    getCssTokens(control) { return formatOverrides(control); },
  };
}
