/*
 * Panel Studio — Generic ``screen`` primitive workbench controller.
 * Works with any ``[data-gp-type="screen"]`` specimen. Supports local
 * screenshot overlays, CSS blend modes, filters, and optional sample canvas art.
 */

import {listen, requireEl} from "./helpers.js";

/**
 * Draw the sample navigation compass/route illustration onto a canvas.
 * @param {HTMLCanvasElement} canvas Preview surface (typically 1200×900).
 */
function drawNavigation(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.strokeStyle = "#548b79";
  ctx.lineWidth = 2;
  for (const radius of [165, 330]) {
    ctx.beginPath();
    ctx.arc(0, 0, radius, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  ctx.font = "bold 36px monospace";
  ctx.fillStyle = "#8bffaf";
  for (let degree = 0; degree < 360; degree += 5) {
    ctx.beginPath();
    ctx.moveTo(0, -330);
    ctx.lineTo(0, degree % 30 ? -316 : -298);
    ctx.stroke();
    if (degree % 30 === 0) {
      const cardinal = ["N", "E", "S", "W"][degree / 90];
      ctx.fillText(cardinal || String(degree / 10), 0, -352);
    }
    ctx.rotate(Math.PI / 36);
  }
  ctx.lineWidth = 5;
  ctx.strokeStyle = "#5bdeff";
  ctx.stroke(new Path2D("M-310 235 L-124 198 L124 -198 L385 -245"));
  for (const [x, y] of [[-124, 198], [124, -198]]) {
    ctx.save();
    ctx.translate(x, y);
    const point = new Path2D("M0 -16 L16 0 L0 16 L-16 0 Z");
    ctx.fillStyle = "black";
    ctx.fill(point);
    ctx.stroke(point);
    ctx.restore();
  }
  ctx.fillStyle = "#5bdeff";
  ctx.font = "bold 28px monospace";
  ctx.fillText("RIDGE", 169, -152);
  ctx.rotate((32 * Math.PI) / 180);
  ctx.fillStyle = "white";
  ctx.fill(
    new Path2D(
      "M0 -52 L7 -40 L7 -9 L50 10 L50 17 L7 10 L6 36 L19 46 L19 50 L0 46 L-19 50 L-19 46 L-6 36 L-7 10 L-50 17 L-50 10 L-7 -9 L-7 -40 Z"
    )
  );
}

/**
 * Create a fresh controller instance for the ``screen`` sidebar panel.
 * @returns {WorkbenchController} Lifecycle controller bound to the screen UI controls.
 */
export function createScreenWorkbench() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {StudioContext | null} */
  let ctx = null;
  /** @type {StudioSpecimenSpec | null} */
  let activeSpec = null;
  /** @type {StudioSpecimenSpec | null} */
  let contextSpec = null;
  /** @type {boolean} */
  let inContext = false;
  /** @type {HTMLElement | null} */
  let displayEl = null;
  /** @type {HTMLElement | null} */
  let originalMediaEl = null;
  /** @type {HTMLImageElement | null} */
  let localImgEl = null;
  /** @type {string | null} */
  let localObjectUrl = null;
  /** @type {string} */
  let activeMode = "";

  /** @type {{ glass: HTMLInputElement, grain: HTMLInputElement, lines: HTMLInputElement, picker: HTMLInputElement, status: HTMLElement, fit: HTMLSelectElement, modesWrap: HTMLElement, modesGroup: HTMLElement, blends: HTMLSelectElement[], filters: HTMLInputElement[] } | null} */
  let inputs = null;

  /**
   * Populate supported CSS blend-mode options once.
   * @param {HTMLSelectElement[]} selects Blend-mode select elements.
   */
  function ensureBlendOptions(selects) {
    const supported = [
      "normal",
      "screen",
      "lighten",
      "plus-lighter",
      "multiply",
      "overlay",
      "soft-light",
      "difference",
    ].filter((mode) => CSS.supports("mix-blend-mode", mode));
    for (const menu of selects) {
      if (menu.options.length > 0) continue;
      for (const mode of supported) {
        menu.add(new Option(mode[0].toUpperCase() + mode.slice(1), mode));
      }
    }
  }

  /**
   * Translate sidebar controls into the standard screen CSS custom properties.
   */
  function paintGlass() {
    if (!ctx || !inputs || !displayEl) return;
    displayEl.style.setProperty("--gp-screen-bg", inputs.glass.value);
    displayEl.style.setProperty("--gp-screen-fit", inputs.fit.value);
    displayEl.classList.toggle("grain", inputs.grain.checked);
    displayEl.classList.toggle("lines", inputs.lines.checked);

    for (const menu of inputs.blends) {
      const target = menu.dataset.screenBlend;
      if (target) displayEl.style.setProperty(`--gp-${target}-blend`, menu.value);
    }

    /** @type {string[]} */
    const effects = [];
    for (const slider of inputs.filters) {
      const filterName = slider.dataset.screenFilter;
      if (filterName) effects.push(`${filterName}(${slider.value}%)`);
      if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
    }
    displayEl.style.setProperty("--gp-media-filter", effects.join(" "));

    const mediaBlend = inputs.blends.find((m) => m.dataset.screenBlend === "media")?.value || "normal";
    ctx.setTelemetry([
      { key: "--gp-screen-bg", value: inputs.glass.value },
      { key: "--gp-media-blend", value: mediaBlend },
      { key: "--gp-screen-fit", value: inputs.fit.value },
      { key: "mode", value: activeMode || "default", wide: true },
    ]);
  }

  /**
   * Switch ``data-demo`` mode when the specimen declares multiple display modes.
   * @param {string} mode Selected mode string (e.g. ``"media"``, ``"html"``, ``"hybrid"``).
   */
  function setDemoMode(mode) {
    if (!displayEl || !inputs) return;
    activeMode = mode;
    displayEl.dataset.demo = mode;
    for (const btn of Array.from(inputs.modesWrap.querySelectorAll("[data-display-mode]"))) {
      const selected = btn.getAttribute("data-display-mode") === mode;
      btn.classList.toggle("active", selected);
      btn.setAttribute("aria-pressed", String(selected));
    }
    paintGlass();
  }

  /**
   * Release any temporary object URL and restore the specimen's original media layer.
   */
  function restoreSample() {
    if (localObjectUrl && ctx) {
      ctx.stage.revokeObjectURL(localObjectUrl);
    }
    localObjectUrl = null;
    if (localImgEl) {
      localImgEl.remove();
      localImgEl = null;
    }
    if (originalMediaEl) {
      originalMediaEl.hidden = false;
    }
    if (inputs) {
      inputs.picker.value = "";
      inputs.status.textContent = "Images stay on this device.";
    }
    if (activeMode === "html" && activeSpec?.modes?.includes("media")) {
      setDemoMode("media");
    }
  }

  /**
   * Restore default glass color, fit, blend modes, and media filters.
   */
  function resetGlass() {
    if (!inputs) return;
    inputs.glass.value = inputs.glass.defaultValue;
    inputs.fit.value = "fill";
    inputs.grain.checked = false;
    inputs.lines.checked = false;
    for (const menu of inputs.blends) {
      menu.value = menu.dataset.screenBlend === "media" ? "screen" : "normal";
    }
    for (const slider of inputs.filters) {
      slider.value = slider.defaultValue;
    }
    paintGlass();
  }

  /**
   * Render the active screen specimen and wire its mode/media/glass controls.
   */
  function renderCurrent() {
    restoreSample();
    displayEl = null;
    originalMediaEl = null;
    activeMode = "";
    if (!ctx || !inputs) return;

    const target = inContext ? contextSpec : activeSpec;
    if (!target) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: inContext
          ? "This pack has no context plate for screen."
          : "This pack has no screen specimens yet.",
      });
      inputs.modesGroup.classList.add("hidden");
      ctx.setTelemetry([]);
      return;
    }

    const html = ctx.pack.templates.get(target.template);
    if (!html) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Missing template "${target.template}" for specimen "${target.id}".`,
      });
      inputs.modesGroup.classList.add("hidden");
      ctx.setTelemetry([]);
      return;
    }

    const box = ctx.stage.renderFragment(html, {
      mode: inContext ? "context" : "hero",
      sizing: target.sizing || "fill",
    });

    const found = ctx.stage.query('[data-gp-type="screen"]', box);
    if (!found || !ctx.stage.isEl(found)) {
      ctx.stage.renderFragment("", {
        mode: "empty",
        emptyMessage: `Template "${target.template}" must contain an element with data-gp-type="screen".`,
      });
      inputs.modesGroup.classList.add("hidden");
      ctx.setTelemetry([]);
      return;
    }

    displayEl = found;
    ctx.stage.mount(displayEl);

    const media = ctx.stage.query(".gp-layer-media", displayEl);
    originalMediaEl = media && ctx.stage.isEl(media) ? media : null;

    const sampleCanvas = ctx.stage.query('canvas[data-studio-sample="nav"]', displayEl);
    if (sampleCanvas && ctx.stage.isCanvas(sampleCanvas)) {
      drawNavigation(sampleCanvas);
    }

    // Build mode buttons only when the specimen declares modes in pack.json.
    inputs.modesWrap.replaceChildren();
    const modes = target.modes || [];
    if (modes.length > 0) {
      inputs.modesGroup.classList.remove("hidden");
      for (const mode of modes) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "seg-btn";
        btn.dataset.displayMode = mode;
        btn.textContent = mode[0].toUpperCase() + mode.slice(1);
        listen(btn, "click", () => setDemoMode(mode), cleanups);
        inputs.modesWrap.appendChild(btn);
      }
      const initial = displayEl.dataset.demo && modes.includes(displayEl.dataset.demo)
        ? displayEl.dataset.demo
        : modes[0];
      activeMode = initial;
      setDemoMode(initial);
    } else {
      inputs.modesGroup.classList.add("hidden");
    }

    resetGlass();
  }

  return {
    activate(specimens, nextContextSpec, nextCtx) {
      this.destroy();
      ctx = nextCtx;
      activeSpec = specimens[0] || null;
      contextSpec = nextContextSpec;
      inContext = false;

      const p = ctx.panelEl;
      const blends = Array.from(p.querySelectorAll("select[data-screen-blend]")).filter(
        (el) => el instanceof HTMLSelectElement
      );
      const filters = Array.from(p.querySelectorAll("input[data-screen-filter]")).filter(
        (el) => el instanceof HTMLInputElement
      );
      ensureBlendOptions(blends);

      inputs = {
        glass: requireEl("screen-color", HTMLInputElement, p),
        grain: requireEl("screen-grain", HTMLInputElement, p),
        lines: requireEl("screen-lines", HTMLInputElement, p),
        picker: requireEl("screen-file", HTMLInputElement, p),
        status: requireEl("screen-status", HTMLElement, p),
        fit: requireEl("screen-fit", HTMLSelectElement, p),
        modesWrap: requireEl("screen-modes-wrap", HTMLElement, p),
        modesGroup: requireEl("screen-modes-group", HTMLElement, p),
        blends,
        filters,
      };

      listen(inputs.glass, "input", paintGlass, cleanups);
      listen(inputs.grain, "change", paintGlass, cleanups);
      listen(inputs.lines, "change", paintGlass, cleanups);
      listen(inputs.fit, "change", paintGlass, cleanups);
      for (const menu of inputs.blends) listen(menu, "change", paintGlass, cleanups);
      for (const slider of inputs.filters) listen(slider, "input", paintGlass, cleanups);

      listen(requireEl("screen-reset", HTMLButtonElement, p), "click", resetGlass, cleanups);
      listen(requireEl("screen-sample", HTMLButtonElement, p), "click", restoreSample, cleanups);

      listen(inputs.picker, "change", () => {
        if (!ctx || !inputs || !displayEl) return;
        const file = inputs.picker.files?.[0];
        if (!file) return;
        if (localObjectUrl) ctx.stage.revokeObjectURL(localObjectUrl);
        localObjectUrl = ctx.stage.createObjectURL(file);

        if (!localImgEl) {
          const frag = ctx.stage.parseFragment('<img class="gp-layer-media" data-studio-local-img="true" alt="Local screenshot" />');
          const imgNode = frag.firstElementChild;
          if (imgNode && ctx.stage.isImg(imgNode)) {
            localImgEl = imgNode;
            imgNode.addEventListener("load", () => {
              if (!inputs) return;
              if (originalMediaEl) originalMediaEl.hidden = true;
              if (localImgEl) {
                localImgEl.hidden = false;
                inputs.status.textContent = `${localImgEl.naturalWidth} × ${localImgEl.naturalHeight} · Local image`;
              }
            });
            imgNode.addEventListener("error", () => {
              restoreSample();
              if (inputs) inputs.status.textContent = "Cannot open image. Try a PNG or JPEG.";
            });
            if (originalMediaEl && originalMediaEl.nextSibling) {
              displayEl.insertBefore(imgNode, originalMediaEl.nextSibling);
            } else {
              displayEl.appendChild(imgNode);
            }
          }
        }
        if (localImgEl) {
          localImgEl.hidden = true;
          localImgEl.src = localObjectUrl;
        }
        inputs.fit.value = "contain";
        paintGlass();
        if (activeMode === "html" && activeSpec?.modes?.includes("media")) {
          setDemoMode("media");
        }
      }, cleanups);

      renderCurrent();
    },

    setViewMode(context) {
      if (inContext === context) return;
      inContext = context;
      renderCurrent();
    },

    getCssTokens() {
      if (!inputs) return "";
      const effects = inputs.filters
        .map((s) => `${s.dataset.screenFilter}(${s.value}%)`)
        .join(" ");
      const lines = [
        `--gp-screen-bg: ${inputs.glass.value};`,
        `--gp-screen-fit: ${inputs.fit.value};`,
        `--gp-media-filter: ${effects};`,
      ];
      for (const menu of inputs.blends) {
        const key = menu.dataset.screenBlend;
        if (key) lines.push(`--gp-${key}-blend: ${menu.value};`);
      }
      return lines.join("\n");
    },

    destroy() {
      restoreSample();
      for (const fn of cleanups) fn();
      cleanups = [];
      displayEl = null;
      originalMediaEl = null;
      inputs = null;
      ctx = null;
    },
  };
}
