/*
 * Panel Studio — Generic ``switch`` primitive workbench controller.
 * Works with any 2-way or 3-way vertical or horizontal switch specimen and
 * includes an optional simulated simulator feedback loop via ``stage.sync()``.
 */

import {computeBoxDimensions, listen, requireEl} from "./helpers.js";

/**
 * Create a fresh controller instance for the ``switch`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the switch UI controls.
 */
export function createSwitchWorkbench() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {Set<number>} */
  const timers = new Set();
  /** @type {PrimitiveSync<string> | null} */
  let positionSync = null;
  /** @type {StudioContext | null} */
  let ctx = null;
  /** @type {StudioSpecimenSpec | null} */
  let activeSpec = null;
  /** @type {StudioSpecimenSpec | null} */
  let contextSpec = null;
  /** @type {HTMLElement | null} */
  let specimen = null;
  /** @type {HTMLElement | null} */
  let assemblyEl = null;
  /** @type {StudioContactHandle | null} */
  let handle = null;
  /** @type {boolean} */
  let inContext = false;
  /** @type {string} */
  let gameState = "center";
  /** @type {string} */
  let requested = "—";
  /** @type {string} */
  let firstPos = "up";
  /** @type {string} */
  let lastPos = "down";

  /** @type {{ layout: HTMLSelectElement, align: HTMLSelectElement, lines: HTMLInputElement, twoWay: HTMLButtonElement, threeWay: HTMLButtonElement, height: HTMLInputElement, syncMode: HTMLSelectElement, syncDelay: HTMLInputElement, syncReject: HTMLInputElement, syncExternal: HTMLButtonElement, syncStatus: HTMLOutputElement, syncMs: HTMLOutputElement, chkBase: HTMLInputElement, chkShaft: HTMLInputElement, chkBounds: HTMLInputElement } | null} */
  let inputs = null;

  /**
   * Clear all pending simulated simulator response timers.
   */
  function clearTimers() {
    for (const id of timers) clearTimeout(id);
    timers.clear();
  }

  /**
   * Update the simulated game status line.
   */
  function reportGame() {
    if (!inputs) return;
    inputs.syncStatus.value =
      inputs.syncMode.value === "local"
        ? "Game disconnected"
        : `Request ${requested} · Game ${gameState}`;
  }

  /**
   * Update position button labels and active highlights.
   * @param {string} state Current displayed switch position.
   */
  function showState(state) {
    if (!ctx || !specimen) return;
    handle?.setState({ state });
    specimen.setAttribute("aria-label", `${specimen.dataset.gpId || "switch"}, ${state}`);
    const choices = Array.from(ctx.panelEl.querySelectorAll("button[data-toggle-state]"));
    for (const choice of choices) {
      const active = choice.getAttribute("data-toggle-state") === state;
      choice.classList.toggle("active", active);
      choice.setAttribute("aria-pressed", String(active));
    }
    ctx.setTelemetry([
      { key: "data-gp-state", value: specimen.dataset.gpState || state },
      { key: "data-gp-axis", value: specimen.dataset.gpAxis || "vertical" },
      { key: "positions", value: specimen.dataset.gpCenter === "true" ? "3-way" : "2-way" },
      { key: "game", value: gameState, wide: true },
    ]);
  }

  /**
   * Restart the simulated game sync session for the current mode and switch state.
   */
  function resetGame() {
    positionSync?.dispose();
    positionSync = null;
    clearTimers();
    if (!ctx || !inputs || !specimen) return;

    gameState = specimen.dataset.gpState || (specimen.dataset.gpCenter === "true" ? "center" : lastPos);
    requested = "—";
    const mode = inputs.syncMode.value;
    if (mode !== "local" && mode !== "optimistic" && mode !== "authoritative") return;

    inputs.syncDelay.disabled = inputs.syncReject.disabled = inputs.syncExternal.disabled = mode === "local";
    positionSync = ctx.stage.sync({
      mode,
      initial: gameState,
      render: showState,
      timeoutMs: 900,
      send: (value) => {
        if (!inputs || inputs.syncMode.value === "local") return;
        requested = value;
        reportGame();
        const refused = inputs.syncReject.checked;
        const id = window.setTimeout(() => {
          timers.delete(id);
          if (!refused) gameState = value;
          positionSync?.receive(gameState);
          reportGame();
        }, inputs.syncDelay.valueAsNumber);
        timers.add(id);
      },
    });
    reportGame();
  }

  /**
   * Resize the stage hero box using the switch's aspect ratio.
   */
  function applySize() {
    if (!ctx || !inputs || !activeSpec || inContext) return;
    const dims = computeBoxDimensions(inputs.height.valueAsNumber, activeSpec.aspect, "height");
    ctx.stage.setBoxSize(dims.widthPx, dims.heightPx);
  }

  /**
   * Apply layer visibility toggles and wireframe bounds to the switch element.
   */
  function applyLayers() {
    if (!inputs || !specimen) return;
    specimen.classList.toggle("hide-bg", !inputs.chkBase.checked);
    specimen.classList.toggle("hide-shaft", !inputs.chkShaft.checked);
    specimen.classList.toggle("show-bounds", inputs.chkBounds.checked);
  }

  /**
   * Align position buttons to vertical (``up``/``down``) or horizontal (``left``/``right``).
   */
  function syncAxisAndTravelUi() {
    if (!ctx || !inputs || !specimen) return;
    const horizontal = specimen.dataset.gpAxis === "horizontal";
    firstPos = horizontal ? "left" : "up";
    lastPos = horizontal ? "right" : "down";
    const three = specimen.dataset.gpCenter === "true";

    const choices = Array.from(ctx.panelEl.querySelectorAll("button[data-toggle-state]"));
    for (const choice of choices) {
      const slot = choice.getAttribute("data-toggle-slot");
      if (slot === "first") {
        choice.setAttribute("data-toggle-state", firstPos);
        choice.textContent = horizontal ? "Left" : "Up";
      } else if (slot === "center") {
        choice.classList.toggle("hidden", !three);
      } else if (slot === "last") {
        choice.setAttribute("data-toggle-state", lastPos);
        choice.textContent = horizontal ? "Right" : "Down";
      }
    }
    inputs.twoWay.classList.toggle("active", !three);
    inputs.twoWay.setAttribute("aria-pressed", String(!three));
    inputs.threeWay.classList.toggle("active", three);
    inputs.threeWay.setAttribute("aria-pressed", String(three));
  }

  /**
   * Render and mount either the hero switch or its optional context plate.
   */
  function renderCurrent() {
    positionSync?.dispose();
    positionSync = null;
    clearTimers();
    specimen = null;
    assemblyEl = null;
    handle = null;

    if (!ctx || !inputs) return;
    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for switch."
          : "This pack has no switch specimens yet.",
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

    const dims = computeBoxDimensions(inputs.height.valueAsNumber, target.aspect, "height");
    const box = ctx.stage.renderFragment(html, {
      mode: inContext ? "context" : "hero",
      sizing: target.sizing || "box",
      widthPx: dims.widthPx,
      heightPx: dims.heightPx,
    });

    const found = ctx.stage.query('[data-gp-type="switch"]', box);
    if (!found || !ctx.stage.isEl(found)) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Template "${target.template}" must contain an element with data-gp-type="switch".`,
      });
      ctx.setTelemetry([]);
      return;
    }

    specimen = found;
    const foundAssembly = ctx.stage.query(".gp-assembly", box);
    assemblyEl = foundAssembly && ctx.stage.isEl(foundAssembly) ? foundAssembly : null;

    // Enable marking controls only when the specimen actually contains strips/assembly.
    const hasSideOrEnd = Boolean(assemblyEl && ctx.stage.query(".side-labels, .end-labels", assemblyEl));
    inputs.layout.disabled = !assemblyEl;
    inputs.align.disabled = !hasSideOrEnd;
    inputs.lines.disabled = !assemblyEl;

    if (assemblyEl) {
      assemblyEl.dataset.layout = inputs.layout.value;
      assemblyEl.classList.toggle("with-lines", inputs.lines.checked);
      for (const strip of ctx.stage.queryAll(".side-labels, .end-labels", assemblyEl)) {
        strip.setAttribute("data-gp-align", inputs.align.value);
      }
    }

    handle = ctx.stage.mountContact(found, {
      onSelect(position) {
        if (!specimen) return;
        if (position === null) {
          const current = specimen.dataset.gpState;
          const two = specimen.dataset.gpCenter !== "true";
          const next = current === firstPos ? (two ? lastPos : "center") : current === "center" ? lastPos : firstPos;
          positionSync?.request(next);
        } else if (typeof position === "string") {
          positionSync?.request(position);
        }
      },
    });

    syncAxisAndTravelUi();
    applyLayers();
    applySize();
    resetGame();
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
        layout: requireEl("switch-labels", HTMLSelectElement, p),
        align: requireEl("switch-align", HTMLSelectElement, p),
        lines: requireEl("switch-lines", HTMLInputElement, p),
        twoWay: requireEl("two-way", HTMLButtonElement, p),
        threeWay: requireEl("three-way", HTMLButtonElement, p),
        height: requireEl("toggle-height", HTMLInputElement, p),
        syncMode: requireEl("sync-mode", HTMLSelectElement, p),
        syncDelay: requireEl("sync-delay", HTMLInputElement, p),
        syncReject: requireEl("sync-reject", HTMLInputElement, p),
        syncExternal: requireEl("sync-external", HTMLButtonElement, p),
        syncStatus: requireEl("sync-status", HTMLOutputElement, p),
        syncMs: requireEl("sync-ms", HTMLOutputElement, p),
        chkBase: requireEl("toggle-base", HTMLInputElement, p),
        chkShaft: requireEl("toggle-shaft", HTMLInputElement, p),
        chkBounds: requireEl("toggle-bounds", HTMLInputElement, p),
      };

      if (activeSpec?.defaultSize) {
        inputs.height.value = String(activeSpec.defaultSize);
      }

      listen(inputs.layout, "change", () => {
        if (assemblyEl && inputs) assemblyEl.dataset.layout = inputs.layout.value;
      }, cleanups);
      listen(inputs.align, "change", () => {
        if (!assemblyEl || !inputs || !ctx) return;
        for (const strip of ctx.stage.queryAll(".side-labels, .end-labels", assemblyEl)) {
          strip.setAttribute("data-gp-align", inputs.align.value);
        }
      }, cleanups);
      listen(inputs.lines, "change", () => {
        if (assemblyEl && inputs) assemblyEl.classList.toggle("with-lines", inputs.lines.checked);
      }, cleanups);

      for (const modeBtn of [inputs.twoWay, inputs.threeWay]) {
        listen(modeBtn, "click", () => {
          if (!specimen || !inputs) return;
          const three = modeBtn === inputs.threeWay;
          specimen.dataset.gpCenter = String(three);
          syncAxisAndTravelUi();
          if (!three && specimen.dataset.gpState === "center") {
            showState(lastPos);
          }
          resetGame();
        }, cleanups);
      }

      for (const choice of Array.from(p.querySelectorAll("button[data-toggle-state]"))) {
        listen(choice, "click", () => {
          const targetState = choice.getAttribute("data-toggle-state");
          if (targetState) positionSync?.request(targetState);
        }, cleanups);
      }

      listen(inputs.height, "input", applySize, cleanups);
      listen(inputs.syncMode, "change", resetGame, cleanups);
      listen(inputs.syncDelay, "input", () => {
        if (inputs) inputs.syncMs.value = `${inputs.syncDelay.value} ms`;
      }, cleanups);
      listen(inputs.syncExternal, "click", () => {
        gameState = gameState === firstPos ? lastPos : firstPos;
        positionSync?.receive(gameState);
        reportGame();
      }, cleanups);

      for (const chk of [inputs.chkBase, inputs.chkShaft, inputs.chkBounds]) {
        listen(chk, "change", applyLayers, cleanups);
      }

      renderCurrent();
    },

    setViewMode(context) {
      if (inContext === context) return;
      inContext = context;
      renderCurrent();
    },

    getCssTokens() {
      if (!specimen) return "";
      const span = specimen.dataset.gpSpan;
      const lines = [`/* data-gp-state="${specimen.dataset.gpState || "center"}" */`];
      if (span) lines.push(`/* data-gp-span="${span}" */`);
      return lines.join("\n");
    },

    destroy() {
      positionSync?.dispose();
      positionSync = null;
      clearTimers();
      for (const fn of cleanups) fn();
      cleanups = [];
      specimen = null;
      assemblyEl = null;
      handle = null;
      inputs = null;
      ctx = null;
    },
  };
}
