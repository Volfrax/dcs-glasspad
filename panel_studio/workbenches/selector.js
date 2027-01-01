import {listen, requireEl} from "./helpers.js";

/** @returns {WorkbenchController} Preview selector detents using the shared input handler. */
export function createSelectorWorkbench() {
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {((context: boolean) => void) | null} */
  let render = null;
  return {
    activate(specimens, contextSpec, ctx) {
      this.destroy();
      const positions = requireEl("selector-positions", HTMLElement, ctx.panelEl);
      // Rebind the position preview whenever the stage replaces the artwork.
      render = context => {
        for (const dispose of cleanups.splice(0)) dispose();
        const target = context ? contextSpec : specimens[0];
        const html = target && ctx.pack.templates.get(target.template);
        positions.replaceChildren();
        ctx.setTelemetry([]);
        if (!target || !html) {
          ctx.stage.renderFragment("", {mode: "empty", emptyMessage: "No selector in this pack."});
          return;
        }
        const root = ctx.stage.renderFragment(html, {
          mode: context ? "context" : "hero", sizing: target.sizing || "fill",
        });
        const tail = requireEl("selector-tail", HTMLInputElement, ctx.panelEl);
        const tailValue = requireEl("selector-tail-value", HTMLElement, ctx.panelEl);
        /** Preview the horizontal ends of radial connector lines. */
        const updateTail = () => {
          tailValue.textContent = tail.value + "%";
          for (const strip of ctx.stage.queryAll(".gp-strip[data-gp-linked]", root)) {
            if (ctx.stage.isEl(strip) && strip.dataset.gpAxis === "radial") {
              strip.style.setProperty("--gp-line-tail", tail.value + "cqmin");
            }
          }
        };
        listen(tail, "input", updateTail, cleanups);
        // Only preview effects the skin opted into. Keep the original targets
        // so switching an effect back on restores exactly those parts.
        for (const [id, effect] of [["selector-bevel", "gp-bevel"], ["selector-shadow", "gp-cast-shadow"]]) {
          const toggle = requireEl(id, HTMLInputElement, ctx.panelEl);
          const parts = Array.from(root.querySelectorAll("." + effect));
          toggle.disabled = !parts.length;
          /** Apply this preview switch without editing the skin or SVGs. */
          const update = () => {
            for (const part of parts) part.classList.toggle(effect, toggle.checked);
          };
          listen(toggle, "change", update, cleanups);
          update();
        }
        // Each selector owns its detent count and preview slider.
        /** @type {Map<string, TelemetryField>} */
        const readings = new Map();
        for (const node of ctx.stage.queryAll('[data-gp-type="selector"]', root)) {
          if (!ctx.stage.isEl(node)) continue;
          const count = Number(node.dataset.gpCount);
          const name = node.getAttribute("aria-label") || node.dataset.gpId || "Position";
          const row = document.createElement("label");
          row.className = "slider-row";
          const label = document.createElement("span");
          label.textContent = name;
          const slider = document.createElement("input");
          slider.type = "range";
          slider.min = "1";
          slider.max = String(count);
          const value = document.createElement("code");
          row.append(label, slider, value);
          positions.append(row);
          const handle = ctx.stage.mountContact(node, {
            onSelect(index) {
              if (typeof index === "number") show(index);
            },
          });
          /** @param {number} index Zero-based detent from a gesture or preview slider. */
          function show(index) {
            handle.setState({index});
            slider.value = String(index + 1);
            value.textContent = slider.value;
            readings.set(name, {key: name, value: slider.value + " / " + count});
            ctx.setTelemetry([...readings.values()]);
          }
          listen(slider, "input", () => show(slider.valueAsNumber - 1), cleanups);
          show(Math.floor(count / 2));
        }
        updateTail();
      };
      render(false);
    },
    setViewMode(context) { render?.(context); },
    getCssTokens() { return ""; },
    destroy() {
      for (const dispose of cleanups.splice(0)) dispose();
      render = null;
    },
  };
}
