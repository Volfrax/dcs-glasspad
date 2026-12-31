import {listen, requireEl} from "./helpers.js";

/**
 * Preview the same mounted readout and formatter used by aircraft panels.
 * @returns {WorkbenchController} Controller for the fixed display sidebar.
 */
export function createFixedWorkbench() {
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {(context: boolean) => void} */
  let render = () => {};
  let tokens = "";

  return {
    activate(specimens, contextSpec, ctx) {
      this.destroy();
      const panel = ctx.panelEl;
      /** @param {string} key Field suffix. @returns Input in the sidebar. */
      const input = key => requireEl("fixed-" + key, HTMLInputElement, panel);
      /** @param {string} key Field suffix. @returns Menu in the sidebar. */
      const menu = key => requireEl("fixed-" + key, HTMLSelectElement, panel);
      const value = input("input"), count = input("count"), font = menu("font");
      const light = input("light"), gap = input("gap"), rib = input("rib");
      const ghost = input("ghost"), frame = input("frame");
      const fields = {
        gpFormat: menu("format"), gpAlign: menu("align"), gpPad: menu("pad"),
        gpDecimals: menu("places"), gpDecimalMode: menu("mode"),
      };
      /** @type {StudioContactHandle[]} */
      let handles = [];
      let context = false;

      /** Change only the displayed value and skin during ordinary adjustment. */
      function paint() {
        for (const slider of [light, gap, rib]) {
          if (slider.nextElementSibling) slider.nextElementSibling.textContent = slider.value + "%";
        }
        const styles = new Map([
          ["--gp-cell-gap", gap.value + "cqh"],
          ["--gp-divider-width", rib.value + "cqh"],
          ["--gp-inactive-glyph", ghost.checked ? '"8"' : "none"],
          ["--gp-cell-frame", frame.checked ? "inset 0 0 0 1.5cqh #191918" : "none"],
          ["--gp-display-font", font.value],
        ]);
        tokens = Array.from(styles, ([key, val]) => val ? key + ": " + val + ";" : "").join("\n").trim();
        for (const handle of handles) {
          for (const [key, val] of styles) handle.el.style.setProperty(key, val);
          handle.setState({text: value.value, lit: light.valueAsNumber / 100});
        }
        ctx.setTelemetry([
          {key:"Cells", value:count.value}, {key:"Format", value:fields.gpFormat.value},
          {key:"Brightness", value:light.value + "%"},
          {key:"Capacity", value:handles.some(h => h.el.dataset.gpOverflow) ? "OVERFLOW" : "OK"},
        ]);
      }

      /** @param {boolean} reset Read defaults from a fresh specimen before mounting. */
      function mount(reset) {
        const spec = context ? contextSpec : specimens[0];
        const html = spec && ctx.pack.templates.get(spec.template);
        handles = [];
        if (!spec || !html) {
          ctx.stage.renderFragment("", {mode:"empty", emptyMessage:"No fixed displays in this pack."});
          ctx.setTelemetry([]);
          return;
        }
        const box = ctx.stage.renderFragment(html, {mode:context ? "context" : "hero", sizing:"fill"});
        for (const el of ctx.stage.queryAll('[data-gp-type="fixed_display"]', box)) {
          if (!ctx.stage.isEl(el)) continue;
          const d = el.dataset;
          if (reset && !handles.length) {
            const css = ctx.stage.getComputedStyle(el);
            value.value = d.preview ?? el.textContent.trim();
            count.value = d.gpLength || "4";
            fields.gpFormat.value = d.gpFormat || "text";
            fields.gpAlign.value = d.gpAlign || (d.gpFormat === "number" ? "right" : "left");
            fields.gpPad.value = d.gpPad || "blank";
            fields.gpDecimals.value = d.gpDecimals || "0";
            fields.gpDecimalMode.value = d.gpDecimalMode || "cell";
            font.value = "";
            light.value = "100";
            gap.value = String(parseFloat(css.getPropertyValue("--gp-cell-gap")) || 0);
            rib.value = String(parseFloat(css.getPropertyValue("--gp-divider-width")) || 0);
            ghost.checked = css.getPropertyValue("--gp-inactive-glyph").includes("8");
            frame.checked = css.getPropertyValue("--gp-cell-frame").includes("inset");
          }
          if (!reset) {
            d.gpLength = count.value;
            for (const [key, field] of Object.entries(fields)) d[key] = field.value;
          }
          handles.push(ctx.stage.mountContact(el));
        }
        for (const field of [fields.gpPad, fields.gpDecimalMode, fields.gpDecimals]) {
          field.disabled = fields.gpFormat.value === "text";
        }
        paint();
      }

      // Formatting is mount-time configuration. Remount only when it changes.
      for (const field of [count, ...Object.values(fields)]) {
        listen(field, "change", () => {
          if (!count.value || !count.validity.valid) count.value = handles[0]?.el.dataset.gpLength || "4";
          mount(false);
        }, cleanups);
      }
      for (const field of [value, font, light, gap, rib, ghost, frame]) listen(field, "input", paint, cleanups);
      listen(requireEl("fixed-reset", HTMLButtonElement, panel), "click", () => mount(true), cleanups);
      render = next => { context = next; mount(true); };
      render(false);
    },
    setViewMode(context) { render(context); },
    getCssTokens() { return tokens; },
    destroy() {
      for (const cleanup of cleanups.splice(0)) cleanup();
      render = () => {};
      tokens = "";
    },
  };
}

