/*
 * GlassPad Panel Studio — Generic pluggable pack loader & shell controller.
 * Discovers Studio Packs from ``GET /api/packs``, isolates each pack inside
 * ``stage.html`` with ``<base href>``, and delegates primitive controls to the
 * modular workbenches under ``./workbenches/``.
 */

import {requireEl, resolvePackUrl} from "./workbenches/helpers.js";
import {createButtonWorkbench} from "./workbenches/button.js";
import {createRockerWorkbench} from "./workbenches/rocker.js";
import {createSwitchWorkbench} from "./workbenches/switch.js";
import {createLampWorkbench} from "./workbenches/lamp.js";
import {createSelectorWorkbench} from "./workbenches/selector.js";
import {createFixedWorkbench} from "./workbenches/fixed_display.js";
import {createScreenWorkbench} from "./workbenches/screen.js";

(() => {
  /** @type {StudioPrimitiveKind[]} */
  const PRIMITIVE_ORDER = ["button", "rocker", "switch", "selector", "lamp", "screen", "fixed_display"];
  const DEFAULT_BG_COLOR = "#464741";

  const appShell = requireEl("app-shell", HTMLElement);
  const packSelect = requireEl("pack-select", HTMLSelectElement);
  const reloadBtn = requireEl("reload-pack-btn", HTMLButtonElement);
  const contextBtn = requireEl("context-btn", HTMLButtonElement);
  const controlsBtn = requireEl("controls-btn", HTMLButtonElement);
  const stageTitle = requireEl("stage-title", HTMLElement);
  const stageHint = requireEl("stage-hint", HTMLElement);
  const specimenTabsEl = requireEl("specimen-tabs", HTMLElement);
  const stageFrame = requireEl("stage-frame", HTMLIFrameElement);
  const telemetryStrip = requireEl("telemetry-strip", HTMLElement);
  const bgColorInput = requireEl("stage-bg-color", HTMLInputElement);
  const bgTextureInput = requireEl("stage-bg-texture", HTMLInputElement);
  const bgResetBtn = requireEl("stage-bg-reset", HTMLButtonElement);
  const copyCssBtn = requireEl("btn-copy-css", HTMLButtonElement);
  const copyCssStatus = requireEl("copy-css-status", HTMLElement);
  const primTabs = Array.from(document.querySelectorAll(".prim-tab[data-prim]"));

  /** @type {Record<StudioPrimitiveKind, WorkbenchController>} */
  const controllers = {
    button: createButtonWorkbench(),
    rocker: createRockerWorkbench(),
    switch: createSwitchWorkbench(),
    lamp: createLampWorkbench(),
    selector: createSelectorWorkbench(),
    screen: createScreenWorkbench(),
    fixed_display: createFixedWorkbench(),
  };

  /** @type {StageBridge | null} */
  let stage = null;
  /** @type {StudioPackSummary[]} */
  let packSummaries = [];
  /** @type {LoadedStudioPack | null} */
  let activePack = null;
  /** @type {StudioPrimitiveKind} */
  let activePrim = PRIMITIVE_ORDER[0];
  /** @type {string} */
  let activeSpecimenId = "";
  /** @type {boolean} */
  let inContext = false;
  /** @type {number} */
  let cacheKey = 1;
  /** @type {string} */
  let loadedEnvKey = "";
  /** @type {StudioBackdropSpec} */
  let activeBackdrop = { color: DEFAULT_BG_COLOR, texture: true };

  /**
   * Wait until the same-origin ``stage.html`` iframe exposes ``window.studioStage``.
   * @returns {Promise<StageBridge>} Initialized stage bridge.
   */
  function waitForStage() {
    if (stageFrame.contentWindow?.studioStage) {
      return Promise.resolve(stageFrame.contentWindow.studioStage);
    }
    return new Promise((resolve) => {
      const check = () => {
        const bridge = stageFrame.contentWindow?.studioStage;
        if (bridge) {
          window.removeEventListener("studio-stage-ready", check);
          stageFrame.removeEventListener("load", check);
          resolve(bridge);
        }
      };
      window.addEventListener("studio-stage-ready", check);
      stageFrame.addEventListener("load", check);
      window.setTimeout(check, 200);
    });
  }

  /**
   * Sync the URL query parameters so deep-links and reloads preserve the view.
   */
  function syncUrlState() {
    const url = new URL(window.location.href);
    if (activePack) url.searchParams.set("pack", activePack.summary.id);
    url.searchParams.set("prim", activePrim);
    if (activeSpecimenId) url.searchParams.set("specimen", activeSpecimenId);
    else url.searchParams.delete("specimen");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  /**
   * Render key/value telemetry readouts beneath the stage iframe.
   * @param {TelemetryField[]} fields Telemetry fields emitted by the active controller.
   */
  function renderTelemetry(fields) {
    telemetryStrip.replaceChildren();
    if (fields.length === 0) {
      telemetryStrip.classList.add("hidden");
      return;
    }
    telemetryStrip.classList.remove("hidden");
    for (const field of fields) {
      const item = document.createElement("div");
      item.className = field.wide ? "telem-item telem-wide" : "telem-item";
      const k = document.createElement("span");
      k.className = "telem-key";
      k.textContent = field.key;
      const v = document.createElement("code");
      v.className = "telem-val";
      v.textContent = field.value;
      item.append(k, v);
      telemetryStrip.appendChild(item);
    }
  }

  /**
   * Update the workspace header toggles (CONTEXT vs CONTROLS).
   * @param {boolean} context True when showing the 1:1 context view.
   * @param {boolean} controls True when showing the right sidebar controls.
   */
  function showWorkspace(context, controls) {
    inContext = context;
    appShell.classList.toggle("context", context);
    appShell.classList.toggle("preview-only", !controls);
    contextBtn.classList.toggle("active-toggle", context);
    controlsBtn.classList.toggle("active-toggle", controls);
    contextBtn.setAttribute("aria-pressed", String(context));
    controlsBtn.setAttribute("aria-pressed", String(controls));
  }

  /**
   * Apply backdrop color and texture settings to both UI inputs and the stage.
   * @param {string} color Hex color string.
   * @param {boolean} texture Whether to multiply the weathered panel texture.
   */
  function applyBackdrop(color, texture) {
    activeBackdrop = { color, texture };
    bgColorInput.value = color;
    bgTextureInput.checked = texture;
    stage?.setBackdrop(color, texture);
  }

  /**
   * Validate and parse a pack's ``pack.json`` and referenced ``templates`` HTML file.
   * @param {StudioPackSummary} summary Summary returned by ``GET /api/packs``.
   * @param {number} currentCacheKey Cache-busting counter.
   * @returns {Promise<LoadedStudioPack>} Parsed pack manifest and template lookup map.
   */
  async function loadPack(summary, currentCacheKey) {
    if (summary.error) {
      throw new Error(summary.error);
    }
    const manifestUrl = resolvePackUrl(summary.manifestUrl, summary.baseUrl, currentCacheKey);
    const manifestResp = await fetch(manifestUrl, { cache: "no-store" });
    if (!manifestResp.ok) {
      throw new Error(`Failed to fetch ${summary.manifestUrl} (HTTP ${manifestResp.status}).`);
    }
    /** @type {unknown} */
    const raw = await manifestResp.json();
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error(`${summary.manifestUrl} must be a JSON object.`);
    }
    const manifest = /** @type {StudioPackManifest} */ (raw);
    if (typeof manifest.templates !== "string" || !manifest.templates.trim()) {
      throw new Error(`${summary.manifestUrl} is missing a "templates" file path.`);
    }
    if (!Array.isArray(manifest.specimens)) {
      throw new Error(`${summary.manifestUrl} must define a "specimens" array.`);
    }

    const tplUrl = resolvePackUrl(manifest.templates, summary.baseUrl, currentCacheKey);
    const tplResp = await fetch(tplUrl, { cache: "no-store" });
    if (!tplResp.ok) {
      throw new Error(`Failed to fetch templates file "${manifest.templates}" (HTTP ${tplResp.status}).`);
    }
    const tplText = await tplResp.text();
    const doc = new DOMParser().parseFromString(tplText, "text/html");
    /** @type {Map<string, string>} */
    const templates = new Map();
    for (const tpl of Array.from(doc.querySelectorAll("template[id]"))) {
      templates.set(tpl.id, tpl.innerHTML);
    }

    return { summary, manifest, templates, cacheKey: currentCacheKey };
  }

  /**
   * Populate the pack dropdown as a flat list in the order returned by ``/api/packs``.
   * @param {string} selectedId Pack ID to select if present.
   */
  function populatePackSelect(selectedId) {
    packSelect.replaceChildren();
    for (const item of packSummaries) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.error ? `${item.name} (error)` : item.name;
      packSelect.appendChild(opt);
    }
    if (packSummaries.some((p) => p.id === selectedId)) {
      packSelect.value = selectedId;
    } else if (packSummaries.length > 0) {
      packSelect.value = packSummaries[0].id;
    }
  }

  /**
   * Dim primitive tabs that have zero hero specimens in the currently loaded pack.
   */
  function refreshTabAvailability() {
    for (const tab of primTabs) {
      const prim = /** @type {StudioPrimitiveKind | null} */ (tab.getAttribute("data-prim"));
      if (!prim || !PRIMITIVE_ORDER.includes(prim)) continue;
      const count = activePack
        ? activePack.manifest.specimens.filter((s) => s.type === prim && s.role !== "context").length
        : 0;
      tab.classList.toggle("empty-tab", count === 0);
      tab.classList.toggle("active", prim === activePrim);
      tab.setAttribute("aria-pressed", String(prim === activePrim));
    }
  }

  /**
   * Show the active pack + primitive + specimen inside the isolated stage.
   * @param {StudioPrimitiveKind} prim Primitive tab to activate.
   * @param {string} [preferredSpecimenId] Optional hero specimen ID to keep selected.
   */
  async function activateView(prim, preferredSpecimenId) {
    if (!stage) return;
    for (const ctrl of Object.values(controllers)) ctrl.destroy();

    activePrim = prim;
    refreshTabAvailability();

    for (const panel of Array.from(document.querySelectorAll(".ctrl-panel[data-ctrl-panel]"))) {
      panel.classList.toggle("hidden", panel.getAttribute("data-ctrl-panel") !== prim);
    }

    if (!activePack) {
      specimenTabsEl.classList.add("hidden");
      contextBtn.disabled = true;
      renderTelemetry([]);
      return;
    }

    const heroes = activePack.manifest.specimens.filter((s) => s.type === prim && s.role !== "context");
    const contextSpec =
      activePack.manifest.specimens.find((s) => s.type === prim && s.role === "context") || null;

    let selected =
      heroes.find((s) => s.id === preferredSpecimenId) || heroes[0] || null;
    activeSpecimenId = selected ? selected.id : "";

    // Build specimen switcher tabs when there are multiple hero specimens.
    specimenTabsEl.replaceChildren();
    if (heroes.length > 1) {
      specimenTabsEl.classList.remove("hidden");
      for (const spec of heroes) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = spec === selected ? "spec-tab active" : "spec-tab";
        btn.role = "tab";
        btn.setAttribute("aria-selected", String(spec === selected));
        btn.textContent = spec.tabLabel || spec.title;
        btn.addEventListener("click", () => {
          if (spec.id === activeSpecimenId) return;
          void activateView(prim, spec.id);
        });
        specimenTabsEl.appendChild(btn);
      }
    } else {
      specimenTabsEl.classList.add("hidden");
    }

    contextBtn.disabled = !contextSpec;
    if (inContext && !contextSpec) {
      showWorkspace(false, true);
    }

    // Update header title & hint strictly via textContent (never innerHTML).
    if (selected) {
      stageTitle.textContent = inContext && contextSpec ? contextSpec.title : selected.title;
      stageHint.textContent = (inContext && contextSpec ? contextSpec.hint : selected.hint) || "";
    } else {
      stageTitle.textContent = `${activePack.manifest.name} — ${prim}`;
      stageHint.textContent = "";
    }

    // Apply backdrop defaults from specimen > pack > studio default.
    const bd = selected?.backdrop || activePack.manifest.backdrop || {};
    applyBackdrop(
      bd.color || DEFAULT_BG_COLOR,
      typeof bd.texture === "boolean" ? bd.texture : true
    );

    // Load combined pack + specimen stylesheets inside stage.html when changed.
    const sheetPaths = [
      ...(activePack.manifest.stylesheets || []),
      ...(selected?.stylesheets || []),
      ...(contextSpec?.stylesheets || []),
    ];
    const resolvedSheets = sheetPaths.map((href) =>
      resolvePackUrl(href, activePack ? activePack.summary.baseUrl : "/", activePack ? activePack.cacheKey : 1)
    );
    const envKey = `${activePack.summary.baseUrl}|${resolvedSheets.join("|")}`;
    if (envKey !== loadedEnvKey) {
      await stage.setPackEnvironment(activePack.summary.baseUrl, resolvedSheets);
      loadedEnvKey = envKey;
    }

    const panelEl = document.querySelector(`.ctrl-panel[data-ctrl-panel="${prim}"]`);
    if (!(panelEl instanceof HTMLElement)) return;

    const orderedHeroes = selected
      ? [selected, ...heroes.filter((s) => s.id !== selected.id)]
      : heroes;

    controllers[prim].activate(orderedHeroes, contextSpec, {
      stage,
      pack: activePack,
      panelEl,
      setTelemetry: renderTelemetry,
      getBackdrop: () => ({
        color: activeBackdrop.color || DEFAULT_BG_COLOR,
        texture: activeBackdrop.texture !== false,
      }),
    });
    if (inContext && contextSpec) {
      controllers[prim].setViewMode(true);
    }
    syncUrlState();
  }

  /**
   * Fetch ``/api/packs``, populate the selector, and load the requested pack.
   * @param {string} preferredPackId Pack ID to load if available.
   * @param {StudioPrimitiveKind} preferredPrim Primitive tab to restore.
   * @param {string} preferredSpecimenId Specimen ID to restore.
   */
  async function refreshPacksAndLoad(preferredPackId, preferredPrim, preferredSpecimenId) {
    if (!stage) return;
    cacheKey += 1;
    loadedEnvKey = "";
    try {
      const resp = await fetch(`/api/packs?v=${cacheKey}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`GET /api/packs failed (HTTP ${resp.status}).`);
      const data = /** @type {{ packs?: StudioPackSummary[] }} */ (await resp.json());
      packSummaries = Array.isArray(data.packs) ? data.packs : [];
    } catch (err) {
      activePack = null;
      stageTitle.textContent = "Unable to list Studio Packs";
      stageHint.textContent = "";
      stage.renderFragment("", {
        mode: "empty",
        emptyMessage: err instanceof Error ? err.message : String(err),
      });
      renderTelemetry([]);
      return;
    }

    populatePackSelect(preferredPackId);
    const chosen = packSummaries.find((p) => p.id === packSelect.value) || packSummaries[0] || null;
    if (!chosen) {
      activePack = null;
      stageTitle.textContent = "No Studio Packs found";
      stageHint.textContent = "Add studio/pack.json inside an aircraft/<id>/ folder.";
      stage.renderFragment("", {
        mode: "empty",
        emptyMessage: "No Studio Packs were discovered.",
      });
      renderTelemetry([]);
      return;
    }

    try {
      activePack = await loadPack(chosen, cacheKey);
    } catch (err) {
      activePack = null;
      stageTitle.textContent = `Pack error: ${chosen.name}`;
      stageHint.textContent = chosen.manifestUrl;
      refreshTabAvailability();
      stage.renderFragment("", {
        mode: "empty",
        emptyMessage: err instanceof Error ? err.message : String(err),
      });
      renderTelemetry([]);
      return;
    }

    await activateView(preferredPrim, preferredSpecimenId);
  }

  // Wire header & shared tool events.
  for (const tab of primTabs) {
    tab.addEventListener("click", () => {
      const prim = /** @type {StudioPrimitiveKind | null} */ (tab.getAttribute("data-prim"));
      if (!prim || !PRIMITIVE_ORDER.includes(prim)) return;
      if (inContext) showWorkspace(false, true);
      void activateView(prim);
    });
  }

  packSelect.addEventListener("change", () => {
    void refreshPacksAndLoad(packSelect.value, activePrim, "");
  });

  reloadBtn.addEventListener("click", () => {
    // Recreate the stage and its loaded modules. The URL already records the selection.
    window.location.reload();
  });

  contextBtn.addEventListener("click", () => {
    const open = !inContext;
    showWorkspace(open, !open);
    controllers[activePrim].setViewMode(open);
    if (activePack) {
      const contextSpec = activePack.manifest.specimens.find(
        (s) => s.type === activePrim && s.role === "context"
      );
      const heroSpec = activePack.manifest.specimens.find((s) => s.id === activeSpecimenId);
      const target = open && contextSpec ? contextSpec : heroSpec;
      if (target) {
        stageTitle.textContent = target.title;
        stageHint.textContent = target.hint || "";
      }
    }
  });

  controlsBtn.addEventListener("click", () => {
    const showControls = appShell.classList.contains("preview-only");
    showWorkspace(false, showControls);
    controllers[activePrim].setViewMode(false);
  });

  bgColorInput.addEventListener("input", () => {
    applyBackdrop(bgColorInput.value, bgTextureInput.checked);
  });
  bgTextureInput.addEventListener("change", () => {
    applyBackdrop(bgColorInput.value, bgTextureInput.checked);
  });
  bgResetBtn.addEventListener("click", () => {
    const bd = activePack?.manifest.backdrop || {};
    applyBackdrop(bd.color || DEFAULT_BG_COLOR, typeof bd.texture === "boolean" ? bd.texture : true);
  });

  copyCssBtn.addEventListener("click", async () => {
    const tokens = controllers[activePrim].getCssTokens();
    if (!tokens) {
      copyCssStatus.textContent = "Nothing to copy.";
      return;
    }
    try {
      await navigator.clipboard.writeText(tokens);
      copyCssStatus.textContent = "Copied CSS tokens.";
    } catch {
      copyCssStatus.textContent = "Clipboard unavailable.";
    }
    window.setTimeout(() => {
      if (copyCssStatus.textContent !== "") copyCssStatus.textContent = "";
    }, 2200);
  });

  // Boot once stage iframe is ready.
  void (async () => {
    stage = await waitForStage();
    const params = new URLSearchParams(window.location.search);
    const initialPack = params.get("pack") || "";
    const rawPrim = params.get("prim") || PRIMITIVE_ORDER[0];
    const initialPrim = /** @type {StudioPrimitiveKind} */ (
      PRIMITIVE_ORDER.includes(/** @type {StudioPrimitiveKind} */ (rawPrim)) ? rawPrim : PRIMITIVE_ORDER[0]
    );
    const initialSpecimen = params.get("specimen") || "";
    await refreshPacksAndLoad(initialPack, initialPrim, initialSpecimen);
  })();
})();
