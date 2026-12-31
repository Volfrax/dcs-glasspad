/*
 * Panel Studio — Generic ``rocker`` primitive workbench controller.
 * Detects split vs. flat geometry structurally via ``:scope > .gp-half-a``
 * so any aircraft rocker skin works without hardcoding class names.
 */

import {computeBoxDimensions, listen, requireEl} from "./helpers.js";

/**
 * Create a fresh controller instance for the ``rocker`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the rocker UI controls.
 */
export function createRockerWorkbench() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {StudioContext | null} */
  let ctx = null;
  /** @type {StudioSpecimenSpec | null} */
  let activeSpec = null;
  /** @type {StudioSpecimenSpec | null} */
  let contextSpec = null;
  /** @type {HTMLElement | null} */
  let heroEl = null;
  /** @type {StudioContactHandle | null} */
  let heroHandle = null;
  /** @type {boolean} */
  let isSplit = false;
  /** @type {boolean} */
  let inContext = false;
  /** @type {"spring" | "latch"} */
  let rockerMode = "spring";
  /** @type {"auto" | "up" | "center" | "down" | "left" | "right"} */
  let rockerForce = "auto";
  /** @type {string} */
  let currentState = "center";
  /** @type {boolean} */
  let pressed = false;
  // Remember each geometry's fade width independently while comparing specimens.
  const feather = { flat: 100, split: 10 };

  /** @type {{ sldTilt: HTMLInputElement, sldPersp: HTMLInputElement, sldShadow: HTMLInputElement, sldFeather: HTMLInputElement, sldSize: HTMLInputElement, chkBounds: HTMLInputElement } | null} */
  let inputs = null;

  /**
   * Push current rocker telemetry to the bottom readout strip.
   * @param {string} [eventLabel] Optional label describing the latest event.
   */
  function emitTelemetry(eventLabel) {
    if (!ctx || !heroEl || !inputs) return;
    const axis = heroEl.dataset.gpAxis || "vertical";
    const unit = axis === "horizontal" ? "cqw" : "cqh";
    ctx.setTelemetry([
      { key: "data-gp-state", value: heroEl.dataset.gpState || "center" },
      { key: "data-gp-axis", value: axis },
      { key: "--gp-tilt", value: `${Number(inputs.sldTilt.value)}deg` },
      { key: isSplit ? "--gp-tilt-perspective" : "--gp-flat-distance", value: isSplit ? `${inputs.sldPersp.value}${unit}` : (Number(inputs.sldPersp.value) / 100).toFixed(2) },
      { key: "last event", value: eventLabel || "ready", wide: true },
    ]);
  }

  /**
   * Update force-state button labels to match the rocker's travel axis.
   * @param {string} axis Either ``"vertical"`` or ``"horizontal"``.
   */
  function syncAxisButtons(axis) {
    if (!ctx) return;
    const across = axis === "horizontal";
    const forceButtons = Array.from(ctx.panelEl.querySelectorAll(".seg-btn[data-force-rocker]"));
    for (const button of forceButtons) {
      const value = button.getAttribute("data-force-rocker");
      if (value === "auto" || value === "center") continue;
      const first = value === "up" || value === "left";
      const direction = across ? (first ? "left" : "right") : (first ? "up" : "down");
      button.setAttribute("data-force-rocker", direction);
      button.textContent = direction;
      if (button.classList.contains("active")) rockerForce = direction;
    }
  }

  /**
   * Apply tilt angle, perspective distance, shadow opacity, and feather variables.
   */
  function applyRockerVars() {
    if (!ctx || !inputs) return;
    const tilt = Number(inputs.sldTilt.value);
    const persp = Number(inputs.sldPersp.value);
    const shadow = Number(inputs.sldShadow.value);
    const featherVal = isSplit ? feather.split : feather.flat;

    inputs.sldFeather.value = String(featherVal);
    const valTilt = ctx.panelEl.querySelector("#val-rocker-tilt");
    const valPersp = ctx.panelEl.querySelector("#val-rocker-persp");
    const valShadow = ctx.panelEl.querySelector("#val-rocker-shadow");
    const valFeather = ctx.panelEl.querySelector("#val-rocker-feather");
    const axis = heroEl?.dataset.gpAxis || "vertical";
    const unit = axis === "horizontal" ? "cqw" : "cqh";

    if (valTilt) valTilt.textContent = `${tilt.toFixed(1)}deg`;
    if (valPersp) valPersp.textContent = isSplit ? `${persp}${unit}` : `${(persp / 100).toFixed(2)}×`;
    if (valShadow) valShadow.textContent = shadow.toFixed(2);
    if (valFeather) valFeather.textContent = `${featherVal}%`;

    const targets = ctx.stage.queryAll('[data-gp-type="rocker"]');
    for (const node of targets) {
      if (!ctx.stage.isEl(node)) continue;
      const nodeSplit = Boolean(ctx.stage.query(":scope > .gp-half-a", node));
      const nodeAxis = node.dataset.gpAxis || "vertical";
      node.style.setProperty("--gp-tilt", `${tilt}deg`);
      node.style.setProperty("--gp-shadow-feather", `${nodeSplit ? feather.split : feather.flat}%`);
      if (nodeSplit) {
        node.style.setProperty("--gp-tilt-perspective", `${persp}${nodeAxis === "horizontal" ? "cqw" : "cqh"}`);
      } else {
        node.style.setProperty("--gp-flat-distance", String(persp / 100));
      }
      node.style.setProperty("--gp-press-shadow", String(shadow));
    }
    emitTelemetry();
  }

  /**
   * Apply layer visibility checkboxes and wireframe bounds to the hero rocker.
   */
  function applyLayerClasses() {
    if (!ctx || !heroEl || !inputs) return;
    /** @type {Array<[string, string]>} */
    const map = [
      ["rvis-bg", "hide-bg"],
      ["rvis-face", "hide-face"],
      ["rvis-markings", "hide-markings"],
    ];
    for (const [id, cls] of map) {
      const el = ctx.panelEl.querySelector(`#${id}`);
      if (el instanceof HTMLInputElement) {
        heroEl.classList.toggle(cls, !el.checked);
      }
    }
    heroEl.classList.toggle("show-bounds", inputs.chkBounds.checked);
  }

  /**
   * Resize the stage hero box using the active specimen's aspect ratio.
   */
  function applySize() {
    if (!ctx || !inputs || !activeSpec || inContext) return;
    const px = Number(inputs.sldSize.value);
    const valSize = ctx.panelEl.querySelector("#val-rocker-h");
    if (valSize) valSize.textContent = `${px}px`;
    const dims = computeBoxDimensions(px, activeSpec.aspect, "height");
    ctx.stage.setBoxSize(dims.widthPx, dims.heightPx);
  }

  /**
   * Render and mount either the hero rocker or the 1:1 context plate.
   */
  function renderCurrent() {
    if (!ctx || !inputs) return;
    heroEl = null;
    heroHandle = null;
    pressed = false;
    currentState = "center";

    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for rocker."
          : "This pack has no rocker specimens yet.",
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
      for (const node of ctx.stage.queryAll('[data-gp-type="rocker"]', wrap)) {
        if (!ctx.stage.isEl(node)) continue;
        let state = "center";
        const handle = ctx.stage.mountContact(node, {
          onPress: (pos) => {
            if (typeof pos === "string") {
              state = pos;
              handle.setState({ state });
            }
          },
          onSelect: (pos) => {
            if (typeof pos === "string") {
              state = pos;
              handle.setState({ state });
            }
          },
          onRelease: () => {
            if (rockerMode === "spring") {
              state = "center";
              handle.setState({ state });
            }
          },
        });
        handle.setState({ state: "center" });
      }
      applyRockerVars();
      ctx.setTelemetry([]);
      return;
    }

    const dims = computeBoxDimensions(Number(inputs.sldSize.value), target.aspect, "height");
    const box = ctx.stage.renderFragment(html, {
      mode: "hero",
      sizing: target.sizing || "box",
      widthPx: dims.widthPx,
      heightPx: dims.heightPx,
    });
    const el = ctx.stage.query('[data-gp-type="rocker"]', box);
    if (!el || !ctx.stage.isEl(el)) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Template "${target.template}" must contain an element with data-gp-type="rocker".`,
      });
      ctx.setTelemetry([]);
      return;
    }

    heroEl = el;
    isSplit = Boolean(ctx.stage.query(":scope > .gp-half-a", el));
    syncAxisButtons(el.dataset.gpAxis || "vertical");

    const handle = ctx.stage.mountContact(el, {
      onPress: (pos) => {
        pressed = true;
        if (typeof pos === "string") {
          currentState = pos;
          handle.setState({ state: pos });
        }
        emitTelemetry(`onPress -> ${pos} (${el.dataset.gpId})`);
      },
      onSelect: (pos) => {
        if (typeof pos === "string") {
          currentState = pos;
          handle.setState({ state: pos });
        }
        emitTelemetry(`onSelect -> ${pos} (${el.dataset.gpId})`);
      },
      onRelease: (pos, _ev, cancelled) => {
        pressed = false;
        if (rockerForce !== "auto") {
          currentState = rockerForce;
        } else if (rockerMode === "spring") {
          currentState = "center";
        }
        handle.setState({ state: currentState });
        emitTelemetry(
          cancelled ? `onRelease [cancelled] (${el.dataset.gpId})` : `onRelease ${pos} (${el.dataset.gpId})`
        );
      },
    });
    heroHandle = handle;

    currentState = rockerForce !== "auto" ? rockerForce : "center";
    handle.setState({ state: currentState });
    applyRockerVars();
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

      const p = ctx.panelEl;
      inputs = {
        sldTilt: requireEl("sld-rocker-tilt", HTMLInputElement, p),
        sldPersp: requireEl("sld-rocker-persp", HTMLInputElement, p),
        sldShadow: requireEl("sld-rocker-shadow", HTMLInputElement, p),
        sldFeather: requireEl("sld-rocker-feather", HTMLInputElement, p),
        sldSize: requireEl("sld-rocker-h", HTMLInputElement, p),
        chkBounds: requireEl("chk-rocker-bounds", HTMLInputElement, p),
      };

      if (activeSpec?.defaultSize) {
        inputs.sldSize.value = String(activeSpec.defaultSize);
      }

      const modeButtons = Array.from(p.querySelectorAll(".seg-btn[data-rocker-mode]"));
      for (const btn of modeButtons) {
        listen(btn, "click", () => {
          const mode = btn.getAttribute("data-rocker-mode");
          if (mode !== "spring" && mode !== "latch") return;
          rockerMode = mode;
          for (const other of modeButtons) {
            other.classList.toggle("active", other === btn);
          }
          emitTelemetry(`mode -> ${mode}`);
        }, cleanups);
      }

      const forceButtons = Array.from(p.querySelectorAll(".seg-btn[data-force-rocker]"));
      for (const btn of forceButtons) {
        listen(btn, "click", () => {
          const forced = btn.getAttribute("data-force-rocker");
          if (
            forced !== "auto" &&
            forced !== "up" &&
            forced !== "center" &&
            forced !== "down" &&
            forced !== "left" &&
            forced !== "right"
          ) {
            return;
          }
          rockerForce = forced;
          for (const other of forceButtons) {
            other.classList.toggle("active", other === btn);
          }
          if (heroHandle) {
            currentState = forced === "auto" ? (pressed ? currentState : "center") : forced;
            heroHandle.setState({ state: currentState });
          }
          emitTelemetry(`force -> ${forced}`);
        }, cleanups);
      }

      listen(inputs.sldFeather, "input", () => {
        if (!inputs) return;
        feather[isSplit ? "split" : "flat"] = inputs.sldFeather.valueAsNumber;
        applyRockerVars();
      }, cleanups);

      for (const sld of [inputs.sldTilt, inputs.sldPersp, inputs.sldShadow]) {
        listen(sld, "input", applyRockerVars, cleanups);
      }

      const btnReset = p.querySelector("#btn-reset-rocker");
      if (btnReset) {
        listen(btnReset, "click", () => {
          if (!inputs) return;
          inputs.sldTilt.value = "12";
          inputs.sldPersp.value = "360";
          inputs.sldShadow.value = "0.16";
          feather.flat = 100;
          feather.split = 10;
          applyRockerVars();
          emitTelemetry("tilt reset");
        }, cleanups);
      }

      for (const id of ["rvis-bg", "rvis-face", "rvis-markings"]) {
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
      const axis = heroEl?.dataset.gpAxis || "vertical";
      const unit = axis === "horizontal" ? "cqw" : "cqh";
      const perspLine = isSplit
        ? `--gp-tilt-perspective: ${inputs.sldPersp.value}${unit};`
        : `--gp-flat-distance: ${(Number(inputs.sldPersp.value) / 100).toFixed(2)};`;
      return [
        `--gp-tilt: ${Number(inputs.sldTilt.value).toFixed(1)}deg;`,
        perspLine,
        `--gp-press-shadow: ${Number(inputs.sldShadow.value).toFixed(2)};`,
        `--gp-shadow-feather: ${isSplit ? feather.split : feather.flat}%;`,
      ].join("\n");
    },

    destroy() {
      for (const fn of cleanups) fn();
      cleanups = [];
      heroEl = null;
      heroHandle = null;
      inputs = null;
      ctx = null;
    },
  };
}
