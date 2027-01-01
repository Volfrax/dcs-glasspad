import {listen, setOverride, toHexColor} from "./helpers.js";

/**
 * Preview logical layers together regardless of the number of artwork files.
 * The drum window clips both the moving artwork and the stationary overlay.
 * @param {HTMLElement} host Inspector checkbox grid.
 * @param {HTMLElement} root Selected control in the preview document.
 * @param {Array<() => void>} cleanups Selection listener disposers.
 */
export function inspectLayers(host, root, cleanups) {
  host.replaceChildren();
  const groups = [
    ["Background", ".gp-layer-bg"],
    ["Dynamic", ".gp-layer-dynamic, .gp-layer-rotor, .gp-drum-strip, .gp-layer-slider"],
    ["Overlay", ".gp-layer-overlay"],
    ["Layer bounds", ":root"],
  ];
  for (const [caption, selector] of groups) {
    const bounds = selector === ":root";
    const nodes = bounds ? [root] : Array.from(root.querySelectorAll(selector));
    const cls = bounds ? "show-bounds" : "studio-hidden-layer";
    const label = document.createElement("label");
    label.className = "toggle-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.disabled = !nodes.length;
    input.checked = nodes.some(node => node.classList.contains(cls) === bounds);
    listen(input, "change", () => {
      for (const node of nodes) node.classList.toggle(cls, input.checked === bounds);
    }, cleanups);
    label.append(input, caption);
    host.append(label);
  }
}

/**
 * @typedef {[string, string, string, number?, number?, number?]} AppearanceField
 * Label, CSS property, fallback, optional slider minimum, maximum and step.
 */

/**
 * Populate a CSS editing group from computed skin values. Preserve authored
 * units and offer a text field for expressions that cannot fit a slider.
 * @param {HTMLElement} host Inspector settings area.
 * @param {string} title Group heading.
 * @param {AppearanceField[]} fields CSS properties to expose.
 * @param {MountedStudioControl} control Selected primitive.
 * @param {InspectorContext} ctx Inspector and stage bridge.
 * @param {Array<() => void>} cleanups Listener disposers.
 * @param {() => void} [refresh] Repaint non-CSS artwork after an edit.
 */
export function inspectProperties(host, title, fields, control, ctx, cleanups, refresh) {
  const group = document.createElement("div");
  group.className = "ctrl-group";
  const heading = document.createElement("h3");
  heading.textContent = title;
  group.append(heading);
  const css = ctx.stage.getComputedStyle(control.el);
  for (const [label, prop, fallback, min, max, step] of fields) {
    const initial = css.getPropertyValue(prop).trim() || fallback;
    const row = document.createElement("label");
    const caption = document.createElement("span");
    const token = document.createElement("code");
    token.className = "token-name";
    token.textContent = prop;
    caption.append(label, token);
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
      setOverride(control, prop, value);
      refresh?.();
    }, cleanups);
    group.append(row);
  }
  host.append(group);
}
