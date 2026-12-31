/*
 * GlassPad Panel Studio — Isolated preview stage runtime.
 * Loads pack stylesheets and mounts primitives strictly inside the stage
 * iframe's realm so aircraft CSS/DOM never collide with the outer workbench.
 */

import {mount, sync} from "/static/shared/primitives.js";

(() => {
  const stageRoot = document.getElementById("stage-root");
  if (!(stageRoot instanceof HTMLElement)) {
    throw new Error("Stage root element #stage-root is missing.");
  }

  /** @type {HTMLElement | null} */
  let activeHeroBox = null;

  /**
   * Ensure the document has a single ``<base>`` element pointing at ``href``.
   * @param {string} href Absolute or root-relative base URL ending in ``/``.
   */
  function setBaseHref(href) {
    let base = document.head.querySelector("base");
    if (!base) {
      base = document.createElement("base");
      document.head.insertBefore(base, document.head.firstChild);
    }
    base.setAttribute("href", href);
  }

  /**
   * Wait for a dynamically inserted stylesheet link to load or fail.
   * Includes a safety timeout so a stalled asset never locks the workbench.
   * @param {HTMLLinkElement} link Stylesheet link element appended to ``head``.
   * @returns {Promise<void>} Resolves once loaded, errored, or timed out.
   */
  function waitForStylesheet(link) {
    return new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve();
      };
      const timer = window.setTimeout(done, 4000);
      link.addEventListener("load", done, { once: true });
      link.addEventListener("error", done, { once: true });
    });
  }

  /** @type {StageBridge} */
  const bridge = {
    async setPackEnvironment(baseUrl, stylesheets) {
      setBaseHref(baseUrl);
      for (const oldLink of Array.from(document.head.querySelectorAll("link[data-pack-css]"))) {
        oldLink.remove();
      }
      /** @type {Promise<void>[]} */
      const loads = [];
      for (const href of stylesheets) {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.dataset.packCss = "true";
        link.href = href;
        loads.push(waitForStylesheet(link));
        document.head.appendChild(link);
      }
      await Promise.all(loads);
    },

    setBackdrop(color, texture) {
      stageRoot.style.setProperty("--studio-backdrop-color", color);
      stageRoot.classList.toggle("has-texture", texture);
    },

    renderFragment(html, options) {
      stageRoot.replaceChildren();
      activeHeroBox = null;
      stageRoot.classList.toggle("mode-context", options.mode === "context");

      if (options.mode === "empty") {
        const box = document.createElement("div");
        box.className = "stage-empty";
        box.textContent = options.emptyMessage || "No specimen available.";
        stageRoot.appendChild(box);
        return box;
      }

      if (options.mode === "context") {
        const wrap = document.createElement("div");
        wrap.className = "stage-context-wrap";
        wrap.appendChild(bridge.parseFragment(html));
        stageRoot.appendChild(wrap);
        return wrap;
      }

      if (options.sizing === "fill") {
        stageRoot.appendChild(bridge.parseFragment(html));
        return stageRoot;
      }

      const heroBox = document.createElement("div");
      heroBox.className = "stage-hero-box";
      if (typeof options.widthPx === "number" && typeof options.heightPx === "number") {
        heroBox.style.width = `${options.widthPx}px`;
        heroBox.style.height = `${options.heightPx}px`;
      }
      heroBox.appendChild(bridge.parseFragment(html));
      stageRoot.appendChild(heroBox);
      activeHeroBox = heroBox;
      return heroBox;
    },

    setBoxSize(widthPx, heightPx) {
      if (!activeHeroBox) return;
      activeHeroBox.style.width = `${widthPx}px`;
      activeHeroBox.style.height = `${heightPx}px`;
    },

    parseFragment(html) {
      const tpl = document.createElement("template");
      tpl.innerHTML = html;
      return /** @type {DocumentFragment} */ (tpl.content.cloneNode(true));
    },

    mount(el, handlers) {
      return mount(el, handlers);
    },

    mountContact(el, handlers) {
      const handle = mount(el, handlers);
      if ("isMoving" in handle) {
        throw new Error(`Control "${el.dataset.gpId}" unexpectedly mounted as a wheel.`);
      }
      return handle;
    },

    sync(options) {
      return sync(options);
    },

    query(selector, root) {
      return (root || stageRoot).querySelector(selector);
    },

    queryAll(selector, root) {
      return Array.from((root || stageRoot).querySelectorAll(selector));
    },

    isEl(node) {
      return node instanceof HTMLElement;
    },

    isCanvas(node) {
      return node instanceof HTMLCanvasElement;
    },

    isImg(node) {
      return node instanceof HTMLImageElement;
    },

    getComputedStyle(el) {
      return window.getComputedStyle(el);
    },

    createObjectURL(file) {
      return URL.createObjectURL(file);
    },

    revokeObjectURL(url) {
      URL.revokeObjectURL(url);
    },
  };

  window.studioStage = bridge;
  try {
    window.parent.dispatchEvent(new CustomEvent("studio-stage-ready"));
  } catch {
    // Ignore cross-origin host embedding errors; same-origin parent polls fallback too.
  }
})();
