/*
 * Panel Studio — Generic ``button`` primitive workbench controller.
 * Drives any pack specimen built on ``[data-gp-type="button"]`` and ``.gp-layer-*``.
 */

import {computeBoxDimensions, listen, requireEl} from "./helpers.js";

/**
 * Create a fresh controller instance for the ``button`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the button UI controls.
 */
export function createButtonWorkbench() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {StudioContext | null} */
  let ctx = null;
  /** @type {StudioSpecimenSpec | null} */
  let activeSpec = null;
  /** @type {StudioSpecimenSpec | null} */
  let contextSpec = null;
  /** @type {HTMLElement | null} */
  let heroBtn = null;
  /** @type {StudioContactHandle | null} */
  let heroHandle = null;
  /** @type {boolean} */
  let inContext = false;
  /** @type {"momentary" | "toggle"} */
  let interactionMode = "momentary";
  /** @type {boolean} */
  let pressed = false;
  /** @type {number} */
  let lit = 0;

  /** @type {{ sldLit: HTMLInputElement, sldDx: HTMLInputElement, sldDy: HTMLInputElement, sldScale: HTMLInputElement, sldBright: HTMLInputElement, sldSize: HTMLInputElement, chkHoldDown: HTMLInputElement, chkDownOverride: HTMLInputElement, chkBounds: HTMLInputElement } | null} */
  let inputs = null;

  /**
   * Push current button contract fields to the studio telemetry strip.
   * @param {string} [eventLabel] Optional label describing the latest event.
   */
  function emitTelemetry(eventLabel) {
    if (!ctx || !heroBtn || !inputs) return;
    ctx.setTelemetry([
      { key: "data-gp-state", value: heroBtn.dataset.gpState || "up" },
      { key: "data-gp-lit", value: heroBtn.dataset.gpLit || "false" },
      { key: "--gp-lit", value: lit.toFixed(2) },
      { key: "down_override", value: inputs.chkDownOverride.checked && !inputs.chkDownOverride.disabled ? "on (stationary)" : "off" },
      { key: "last event", value: eventLabel || "ready", wide: true },
    ]);
  }

  /**
   * Apply current press motion sliders to the active hero button.
   */
  function applyMotionVars() {
    if (!inputs || !ctx) return;
    const dx = Number(inputs.sldDx.value);
    const dy = Number(inputs.sldDy.value);
    const scale = Number(inputs.sldScale.value);
    const bright = Number(inputs.sldBright.value);

    const valDx = ctx.panelEl.querySelector("#val-dx");
    const valDy = ctx.panelEl.querySelector("#val-dy");
    const valScale = ctx.panelEl.querySelector("#val-scale");
    const valBright = ctx.panelEl.querySelector("#val-bright");
    if (valDx) valDx.textContent = `${dx.toFixed(2)}%`;
    if (valDy) valDy.textContent = `${dy.toFixed(2)}%`;
    if (valScale) valScale.textContent = scale.toFixed(3);
    if (valBright) valBright.textContent = bright.toFixed(2);

    if (!heroBtn) return;
    heroBtn.style.setProperty("--gp-press-dx", `${dx}%`);
    heroBtn.style.setProperty("--gp-press-dy", `${dy}%`);
    heroBtn.style.setProperty("--gp-press-scale", String(scale));
    heroBtn.style.setProperty("--gp-press-filter", `brightness(${bright})`);
  }

  /**
   * Apply the illumination slider readout and update the hero handle.
   * @param {number} value Normalized lamp brightness in ``[0..1]``.
   */
  function setLitUi(value) {
    if (!inputs || !ctx) return;
    lit = Math.max(0, Math.min(1, Number(value) || 0));
    inputs.sldLit.value = lit.toFixed(2);
    const valLit = ctx.panelEl.querySelector("#val-lit");
    if (valLit) valLit.textContent = lit.toFixed(2);
    heroHandle?.setState({ lit });
    emitTelemetry();
  }

  /**
   * Mount or remove the specimen's optional stationary ``down_override`` SVG.
   * @param {boolean} enabled True to insert the override template after ``.gp-layer-face``.
   */
  function applyDownOverride(enabled) {
    if (!ctx || !heroBtn || !activeSpec) return;
    const existing = ctx.stage.query(":scope > .gp-layer-down", heroBtn);
    const tplId = activeSpec.downOverrideTemplate;
    const tplHtml = tplId ? ctx.pack.templates.get(tplId) : undefined;
    if (enabled && tplHtml && !existing) {
      const frag = ctx.stage.parseFragment(tplHtml);
      const face = ctx.stage.query(":scope > .gp-layer-face", heroBtn);
      if (face && face.nextSibling) {
        heroBtn.insertBefore(frag, face.nextSibling);
      } else {
        heroBtn.appendChild(frag);
      }
    } else if ((!enabled || !tplHtml) && existing) {
      existing.remove();
    }
    emitTelemetry(enabled && tplHtml ? "down_override enabled" : "down_override disabled");
  }

  /**
   * Apply layer visibility checkboxes and bounding box outline to the hero button.
   */
  function applyLayerClasses() {
    if (!ctx || !heroBtn || !inputs) return;
    /** @type {Array<[string, string]>} */
    const map = [
      ["vis-bg", "hide-bg"],
      ["vis-face", "hide-face"],
      ["vis-markings", "hide-markings"],
      ["vis-illuminated", "hide-illuminated"],
    ];
    for (const [id, cls] of map) {
      const el = ctx.panelEl.querySelector(`#${id}`);
      if (el instanceof HTMLInputElement) {
        heroBtn.classList.toggle(cls, !el.checked);
      }
    }
    heroBtn.classList.toggle("show-bounds", inputs.chkBounds.checked);
  }

  /**
   * Resize the stage hero box using the active specimen's aspect ratio.
   */
  function applySize() {
    if (!ctx || !inputs || !activeSpec || inContext) return;
    const px = Number(inputs.sldSize.value);
    const valSize = ctx.panelEl.querySelector("#val-size");
    if (valSize) valSize.textContent = `${px}px`;
    const dims = computeBoxDimensions(px, activeSpec.aspect, "button");
    ctx.stage.setBoxSize(dims.widthPx, dims.heightPx);
  }

  /**
   * Render and mount either the hero button specimen or the 1:1 context plate.
   */
  function renderCurrent() {
    if (!ctx || !inputs) return;
    heroBtn = null;
    heroHandle = null;
    pressed = false;

    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for button."
          : "This pack has no button specimens yet.",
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

    if (inContext) {
      const wrap = ctx.stage.renderFragment(html, { mode: "context" });
      const btns = ctx.stage.queryAll('[data-gp-type="button"]', wrap);
      for (const node of btns) {
        if (!ctx.stage.isEl(node)) continue;
        let isLit = false;
        const handle = ctx.stage.mountContact(node, {
          onPress: () => {
            if (interactionMode === "toggle") {
              isLit = !isLit;
              handle.setState({ state: "down", lit: isLit });
            } else {
              handle.setState({ state: "down", lit: 1 });
            }
          },
          onRelease: () => {
            if (interactionMode === "momentary") {
              isLit = false;
              handle.setState({ state: "up", lit: 0 });
            } else {
              handle.setState({ state: "up", lit: isLit });
            }
          },
        });
        handle.setState({ state: "up", lit: 0 });
      }
      ctx.setTelemetry([]);
      return;
    }

    const dims = computeBoxDimensions(Number(inputs.sldSize.value), target.aspect, "button");
    const box = ctx.stage.renderFragment(html, {
      mode: "hero",
      sizing: target.sizing || "box",
      widthPx: dims.widthPx,
      heightPx: dims.heightPx,
    });
    const el = ctx.stage.query('[data-gp-type="button"]', box);
    if (!el || !ctx.stage.isEl(el)) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Template "${target.template}" must contain an element with data-gp-type="button".`,
      });
      ctx.setTelemetry([]);
      return;
    }

    heroBtn = el;
    const hasOverride = Boolean(
      target.downOverrideTemplate && ctx.pack.templates.has(target.downOverrideTemplate)
    );
    inputs.chkDownOverride.disabled = !hasOverride;
    if (!hasOverride) inputs.chkDownOverride.checked = false;

    const handle = ctx.stage.mountContact(el, {
      onPress: () => {
        pressed = true;
        if (interactionMode === "toggle") {
          lit = lit > 0 ? 0 : 1;
        } else {
          lit = 1;
        }
        handle.setState({ state: "down", lit });
        if (inputs) inputs.sldLit.value = lit.toFixed(2);
        const valLit = ctx?.panelEl.querySelector("#val-lit");
        if (valLit) valLit.textContent = lit.toFixed(2);
        emitTelemetry(`onPress (${el.dataset.gpId})`);
      },
      onRelease: (_pos, _ev, cancelled) => {
        pressed = false;
        if (interactionMode === "momentary") {
          lit = 0;
        }
        const nextState = inputs?.chkHoldDown.checked ? "down" : "up";
        handle.setState({ state: nextState, lit });
        if (inputs) inputs.sldLit.value = lit.toFixed(2);
        const valLit = ctx?.panelEl.querySelector("#val-lit");
        if (valLit) valLit.textContent = lit.toFixed(2);
        emitTelemetry(
          cancelled ? `onRelease [cancelled] (${el.dataset.gpId})` : `onRelease (${el.dataset.gpId})`
        );
      },
    });
    heroHandle = handle;

    handle.setState({
      state: inputs.chkHoldDown.checked ? "down" : "up",
      lit,
    });
    applyMotionVars();
    applyDownOverride(inputs.chkDownOverride.checked);
    applyLayerClasses();
    applySize();
    emitTelemetry(`loaded ${target.id}`);
  }

  return {
    activate(specimens, nextContextSpec, nextCtx) {
      this.destroy();
      ctx = nextCtx;
      activeSpec = specimens[0] || null;
      contextSpec = nextContextSpec;
      inContext = false;
      lit = 0;
      pressed = false;

      const p = ctx.panelEl;
      inputs = {
        sldLit: requireEl("sld-lit", HTMLInputElement, p),
        sldDx: requireEl("sld-dx", HTMLInputElement, p),
        sldDy: requireEl("sld-dy", HTMLInputElement, p),
        sldScale: requireEl("sld-scale", HTMLInputElement, p),
        sldBright: requireEl("sld-bright", HTMLInputElement, p),
        sldSize: requireEl("sld-size", HTMLInputElement, p),
        chkHoldDown: requireEl("chk-hold-down", HTMLInputElement, p),
        chkDownOverride: requireEl("chk-down-override", HTMLInputElement, p),
        chkBounds: requireEl("chk-bounds", HTMLInputElement, p),
      };

      if (activeSpec?.defaultSize) {
        inputs.sldSize.value = String(activeSpec.defaultSize);
      }
      inputs.sldLit.value = "0";
      const valLit = p.querySelector("#val-lit");
      if (valLit) valLit.textContent = "0.00";

      const modeButtons = Array.from(p.querySelectorAll(".seg-btn[data-mode]"));
      for (const btn of modeButtons) {
        listen(btn, "click", () => {
          const mode = btn.getAttribute("data-mode");
          if (mode !== "momentary" && mode !== "toggle") return;
          interactionMode = mode;
          for (const other of modeButtons) {
            other.classList.toggle("active", other === btn);
          }
          emitTelemetry(`mode -> ${mode}`);
        }, cleanups);
      }

      listen(inputs.chkHoldDown, "change", () => {
        const nextState = inputs?.chkHoldDown.checked || pressed ? "down" : "up";
        heroHandle?.setState({ state: nextState });
        emitTelemetry(`force down -> ${Boolean(inputs?.chkHoldDown.checked)}`);
      }, cleanups);

      listen(inputs.sldLit, "input", () => setLitUi(Number(inputs?.sldLit.value)), cleanups);

      const btnLitOff = p.querySelector("#btn-lit-off");
      const btnLitOn = p.querySelector("#btn-lit-on");
      const btnResetMotion = p.querySelector("#btn-reset-motion");
      if (btnLitOff) listen(btnLitOff, "click", () => setLitUi(0), cleanups);
      if (btnLitOn) listen(btnLitOn, "click", () => setLitUi(1), cleanups);

      for (const sld of [inputs.sldDx, inputs.sldDy, inputs.sldScale, inputs.sldBright]) {
        listen(sld, "input", applyMotionVars, cleanups);
      }
      if (btnResetMotion) {
        listen(btnResetMotion, "click", () => {
          if (!inputs) return;
          inputs.sldDx.value = "0";
          inputs.sldDy.value = "1";
          inputs.sldScale.value = "0.97";
          inputs.sldBright.value = "0.86";
          applyMotionVars();
          emitTelemetry("motion reset");
        }, cleanups);
      }

      listen(inputs.chkDownOverride, "change", () => {
        applyDownOverride(Boolean(inputs?.chkDownOverride.checked));
      }, cleanups);

      for (const id of ["vis-bg", "vis-face", "vis-markings", "vis-illuminated"]) {
        const el = p.querySelector(`#${id}`);
        if (el instanceof HTMLInputElement) {
          listen(el, "change", applyLayerClasses, cleanups);
        }
      }
      listen(inputs.chkBounds, "change", applyLayerClasses, cleanups);
      listen(inputs.sldSize, "input", applySize, cleanups);

      renderCurrent();
    },

    setViewMode(context) {
      if (inContext === context) return;
      inContext = context;
      renderCurrent();
    },

    getCssTokens() {
      if (!inputs) return "";
      return [
        `--gp-press-dx: ${Number(inputs.sldDx.value).toFixed(2)}%;`,
        `--gp-press-dy: ${Number(inputs.sldDy.value).toFixed(2)}%;`,
        `--gp-press-scale: ${Number(inputs.sldScale.value).toFixed(3)};`,
        `--gp-press-filter: brightness(${Number(inputs.sldBright.value).toFixed(2)});`,
        `--gp-lit: ${lit.toFixed(2)};`,
      ].join("\n");
    },

    destroy() {
      for (const fn of cleanups) fn();
      cleanups = [];
      heroBtn = null;
      heroHandle = null;
      inputs = null;
      ctx = null;
    },
  };
}
