/*
 * DCS GlassPad — C-130J CNI-MU frontend controller.
 * Connects over WebSocket to the FastAPI backend, renders aligned CNI-MU screen
 * elements, drives bezel annunciators, forwards momentary key press/release
 * events, and supports direct tap-to-calibrate on unsettled toggle options.
 */

(() => {
  const screenEl = document.getElementById("cni-screen");
  const liveCanvas = document.getElementById("live-feed-canvas");
  const liveCtx = liveCanvas ? liveCanvas.getContext("2d") : null;
  const lskRailEl = document.querySelector(".lsk-rail");
  const lskLeftButtons = [1, 2, 3, 4, 5, 6].map((n) => document.querySelector(`[data-key="LSK_L${n}"]`));
  const lskRightButtons = [1, 2, 3, 4, 5, 6].map((n) => document.querySelector(`[data-key="LSK_R${n}"]`));
  const VECTOR_LSK_TOPS = ["19.2%", "32.0%", "45.0%", "58.0%", "71.1%", "84.8%"];
  // Measured vertical centers of LSK1..LSK6 value rows inside the exported DCS CNI-MU bitmap.
  const LIVE_LSK_FRACS = [0.190, 0.330, 0.471, 0.612, 0.752, 0.892];
  const stackEl = document.getElementById("cockpit-stack");
  const toggleApBtn = document.getElementById("toggle-ap-btn");
  const workspaceEl = document.getElementById("cni-workspace");
  const placeholderEl = document.getElementById("screen-placeholder");
  const connDot = document.getElementById("conn-dot");
  const connLabel = document.getElementById("conn-label");
  const resetPageBtn = document.getElementById("reset-page-btn");
  const seatButtons = Array.from(document.querySelectorAll(".seat-btn"));
  const swapButtons = Array.from(document.querySelectorAll(".swap-btn"));
  const SWAP_STORAGE_KEY = "cni_panels_swapped";
  const AP_VISIBLE_STORAGE_KEY = "glasspad_ap_visible";

  const ledExec = document.getElementById("led-exec");
  const ledDspy = document.getElementById("led-dspy");
  const ledMsg = document.getElementById("led-msg");
  const ledFail = document.getElementById("led-fail");
  const ledOfst = document.getElementById("led-ofst");

  let ws = null;
  let reconnectTimer = null;
  let activeSeat = "pilot";
  let latestState = null;

  // Live viewport stream state (binary PNG over /ws/stream).
  let liveFeedEnabled = false;
  let liveFeedAvailable = false;
  let liveFeedHasFrame = false;
  let streamWs = null;
  let streamReconnectTimer = null;
  let decodingFrame = false;
  let pendingBlob = null;
  let lastElementsKey = null;
  let lastLskSyncKey = "";

  /**
   * Build the WebSocket endpoint URL for a path matching the page origin.
   * @param {string} [path="/ws"] WebSocket route path.
   * @returns {string} WebSocket URL.
   */
  function getWsUrl(path = "/ws") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}${path}`;
  }

  /**
   * Align left/right LSK buttons with either the vector layout or the exact
   * vertical centers of LSK1..LSK6 inside the letterboxed live viewport image.
   * @param {boolean} showLive True when the live viewport canvas is displayed.
   */
  function syncLskAlignment(showLive, force = false) {
    if (!showLive || !liveCanvas || !screenEl || !lskRailEl || !liveCanvas.width || !liveCanvas.height) {
      if (!force && lastLskSyncKey === "vec") return;
      lastLskSyncKey = "vec";
      for (let i = 0; i < 6; i++) {
        if (lskLeftButtons[i]) {
          lskLeftButtons[i].style.top = VECTOR_LSK_TOPS[i];
          lskLeftButtons[i].style.height = "";
        }
        if (lskRightButtons[i]) {
          lskRightButtons[i].style.top = VECTOR_LSK_TOPS[i];
          lskRightButtons[i].style.height = "";
        }
      }
      return;
    }

    const boxW = screenEl.clientWidth;
    const boxH = screenEl.clientHeight;
    if (boxW <= 0 || boxH <= 0) return;
    const syncKey = `${boxW}x${boxH}:${liveCanvas.width}x${liveCanvas.height}`;
    if (!force && lastLskSyncKey === syncKey) return;

    const railRect = lskRailEl.getBoundingClientRect();
    const screenRect = screenEl.getBoundingClientRect();
    if (railRect.height <= 0) return;
    lastLskSyncKey = syncKey;

    const scale = Math.min(boxW / liveCanvas.width, boxH / liveCanvas.height);
    const drawH = liveCanvas.height * scale;
    const offsetY = (boxH - drawH) / 2;
    const imgTopInRail = (screenRect.top + screenEl.clientTop - railRect.top) + offsetY;
    const stepPct = ((0.1404 * drawH) / railRect.height) * 100;
    const btnHeight = `${Math.min(9.6, stepPct * 0.78).toFixed(2)}%`;

    for (let i = 0; i < 6; i++) {
      const topPct = (((imgTopInRail + LIVE_LSK_FRACS[i] * drawH) / railRect.height) * 100).toFixed(2) + "%";
      if (lskLeftButtons[i]) {
        lskLeftButtons[i].style.top = topPct;
        lskLeftButtons[i].style.height = btnHeight;
      }
      if (lskRightButtons[i]) {
        lskRightButtons[i].style.top = topPct;
        lskRightButtons[i].style.height = btnHeight;
      }
    }
  }

  /**
   * Show the live viewport canvas when streaming, and keep all vector text / "?"
   * toggles completely hidden whenever stream mode is enabled.
   */
  function updateLiveCanvasVisibility(forceLskSync = false) {
    const dcsConnected = Boolean(latestState && latestState.connected);
    const showLive = Boolean(
      liveCanvas && liveFeedEnabled && liveFeedAvailable && liveFeedHasFrame && dcsConnected
    );
    if (screenEl) {
      screenEl.classList.toggle("live-feed-mode", liveFeedEnabled);
    }
    if (liveCanvas) {
      liveCanvas.classList.toggle("hidden", !showLive);
    }
    if (resetPageBtn) {
      resetPageBtn.classList.toggle("hidden", liveFeedEnabled);
    }
    if (liveFeedEnabled) {
      if (showLive) {
        placeholderEl.classList.add("hidden");
      } else {
        placeholderEl.classList.remove("hidden");
        placeholderEl.textContent = dcsConnected ? "WAITING FOR LIVE FEED…" : "WAITING FOR DCS C-130J…";
      }
    } else if (latestState && !(latestState.elements && latestState.elements.length)) {
      placeholderEl.classList.remove("hidden");
      placeholderEl.textContent = dcsConnected ? "NO DISPLAY TEXT" : "WAITING FOR DCS C-130J…";
    }
    syncLskAlignment(showLive, forceLskSync);
  }

  /**
   * Decode a binary PNG blob and draw it onto the live canvas with backpressure
   * so slow tablets always display the freshest frame without queueing lag.
   * @param {Blob} blob Binary PNG frame received from /ws/stream.
   */
  async function decodeAndDrawFrame(blob) {
    if (!liveCanvas || !liveCtx) return;
    if (decodingFrame) {
      pendingBlob = blob;
      return;
    }
    decodingFrame = true;
    try {
      let drawn = false;
      let sizeChanged = false;
      const wasFirstFrame = !liveFeedHasFrame;
      if (typeof createImageBitmap === "function") {
        const bmp = await createImageBitmap(blob);
        try {
          if (liveCanvas.width !== bmp.width || liveCanvas.height !== bmp.height) {
            liveCanvas.width = bmp.width;
            liveCanvas.height = bmp.height;
            sizeChanged = true;
          }
          // Disable smoothing after any canvas resize (resizing resets 2D context state).
          liveCtx.imageSmoothingEnabled = false;
          liveCtx.drawImage(bmp, 0, 0);
          drawn = true;
        } finally {
          bmp.close();
        }
      } else {
        const url = URL.createObjectURL(blob);
        try {
          const img = new Image();
          await new Promise((resolve, reject) => {
            img.onload = resolve;
            img.onerror = reject;
            img.src = url;
          });
          if (liveCanvas.width !== img.naturalWidth || liveCanvas.height !== img.naturalHeight) {
            liveCanvas.width = img.naturalWidth;
            liveCanvas.height = img.naturalHeight;
            sizeChanged = true;
          }
          liveCtx.imageSmoothingEnabled = false;
          liveCtx.drawImage(img, 0, 0);
          drawn = true;
        } finally {
          URL.revokeObjectURL(url);
        }
      }
      if (drawn && liveFeedEnabled) {
        liveFeedAvailable = true;
        liveFeedHasFrame = true;
        if (wasFirstFrame || sizeChanged) {
          updateLiveCanvasVisibility(sizeChanged);
        }
      }
    } catch (_err) {
      // Ignore corrupt or interrupted frames; next frame recovers cleanly.
    } finally {
      decodingFrame = false;
      if (pendingBlob && liveFeedEnabled) {
        const next = pendingBlob;
        pendingBlob = null;
        decodeAndDrawFrame(next);
      } else {
        pendingBlob = null;
      }
    }
  }

  /**
   * Open the binary PNG WebSocket stream if live feed mode is enabled.
   */
  function startLiveStream() {
    if (streamReconnectTimer) {
      clearTimeout(streamReconnectTimer);
      streamReconnectTimer = null;
    }
    if (!liveFeedEnabled) return;
    if (streamWs && (streamWs.readyState === WebSocket.OPEN || streamWs.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const sock = new WebSocket(getWsUrl("/ws/stream"));
    sock.binaryType = "blob";
    streamWs = sock;

    sock.addEventListener("open", () => {
      if (streamWs !== sock) return;
      sock.send(JSON.stringify({ type: "select_seat", seat: activeSeat }));
    });

    sock.addEventListener("message", (event) => {
      if (streamWs !== sock) return;
      if (typeof event.data === "string") {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "stream_status") {
            liveFeedAvailable = Boolean(msg.available);
            if (!liveFeedAvailable) {
              liveFeedHasFrame = false;
            }
            updateLiveCanvasVisibility();
          }
        } catch (_err) {
          // Ignore malformed status packets.
        }
      } else if (event.data instanceof Blob) {
        decodeAndDrawFrame(event.data);
      }
    });

    sock.addEventListener("close", () => {
      if (streamWs !== sock) return;
      streamWs = null;
      liveFeedAvailable = false;
      liveFeedHasFrame = false;
      pendingBlob = null;
      lastElementsKey = null;
      updateLiveCanvasVisibility(true);
      if (liveFeedEnabled) {
        streamReconnectTimer = setTimeout(startLiveStream, 1500);
      }
    });

    sock.addEventListener("error", () => {
      if (streamWs === sock) sock.close();
    });
  }

  /**
   * Close the binary PNG stream and immediately fall back to the vector screen.
   */
  function stopLiveStream() {
    if (streamReconnectTimer) {
      clearTimeout(streamReconnectTimer);
      streamReconnectTimer = null;
    }
    pendingBlob = null;
    liveFeedAvailable = false;
    liveFeedHasFrame = false;
    if (streamWs) {
      const sock = streamWs;
      streamWs = null;
      sock.close();
    }
    updateLiveCanvasVisibility();
  }

  /**
   * Send a JSON message over the active WebSocket connection.
   * @param {object} payload Message object to transmit.
   */
  function sendMsg(payload) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }

  /**
   * Update the top-bar connection indicator badge.
   * @param {boolean} wsOpen Whether the browser-to-server WebSocket is open.
   * @param {boolean} dcsConnected Whether DCS has sent a recent UDP heartbeat.
   * @param {string} aircraft Active aircraft name from DCS.
   */
  function updateConnectionUi(wsOpen, dcsConnected, aircraft) {
    if (!wsOpen) {
      connDot.classList.remove("connected");
      connLabel.textContent = "SERVER OFFLINE";
      return;
    }
    if (dcsConnected) {
      connDot.classList.add("connected");
      connLabel.textContent = aircraft ? aircraft : "DCS LINKED";
    } else {
      connDot.classList.remove("connected");
      connLabel.textContent = "NO DCS DATA";
    }
  }

  /**
   * Update hardware bezel annunciator LEDs and the EXEC key light bar.
   * @param {object} lights Map of light names to 0..1 brightness values.
   */
  function updateLights(lights = {}) {
    ledExec.classList.toggle("lit", (lights.exec || 0) > 0.2);
    ledDspy.classList.toggle("lit-green", (lights.dspy || 0) > 0.2);
    ledMsg.classList.toggle("lit-green", (lights.msg || 0) > 0.2);
    ledFail.classList.toggle("lit-amber", (lights.fail || 0) > 0.2);
    ledOfst.classList.toggle("lit-green", (lights.ofst || 0) > 0.2);
  }

  /**
   * Send a user tap-to-calibrate choice for a toggle option.
   * @param {string} groupId Toggle group identifier on the current page.
   * @param {number} optionIdx Clicked option index.
   * @param {string} guid Live DCS element GUID for the clicked option.
   */
  function calibrateOption(groupId, optionIdx, guid) {
    if (!latestState || !latestState.page_id) return;
    const group = (latestState.toggle_groups || []).find((g) => g.group_id === groupId);
    if (!group) return;

    const options = (group.options || []).map((opt) => ({
      option_idx: opt.option_idx,
      guid: opt.guid,
    }));

    sendMsg({
      type: "calibrate_toggle",
      seat: activeSeat,
      page_id: latestState.page_id,
      group_id: groupId,
      active_option_idx: optionIdx,
      active_guid: guid,
      options,
    });
  }

  /**
   * Translate DCS CNI-MU bitmap font glyph aliases into standard Unicode for display.
   * In cni_font.dds, ASCII caret ("^") is drawn as the degree symbol ("°"),
   * and ASCII "]" (code 93) is drawn as a required-entry box ("▯").
   * Paired brackets such as "[E]" or "[+]" are preserved as literal brackets.
   * @param {string} rawText Raw text string reported by DCS list_indication().
   * @returns {string} Display-ready string with glyph substitutions applied.
   */
  function formatCniDisplayText(rawText) {
    return rawText
      .replace(/\^/g, "°")
      .replace(/(\[[^\[\]]*\])|\]/g, (_match, bracketed) => (bracketed ? bracketed : "\u25AF"));
  }

  /**
   * Render all aligned CNI-MU text elements into the screen container.
   * @param {object} state State payload received from the backend WebSocket.
   */
  function renderScreen(state) {
    latestState = state;
    updateConnectionUi(true, Boolean(state.connected), state.aircraft || "");
    updateLights(state.lights);
    if (window.GlassPadAP && typeof window.GlassPadAP.render === "function") {
      window.GlassPadAP.render(state.ap, Boolean(state.connected));
    }

    const wantsLive = Boolean(state.live_feed);
    if (wantsLive !== liveFeedEnabled) {
      liveFeedEnabled = wantsLive;
      lastElementsKey = null;
      if (liveFeedEnabled) {
        startLiveStream();
      } else {
        stopLiveStream();
      }
    }

    const elements = state.elements || [];

    // Skip creating vector elements completely while stream mode is enabled.
    if (liveFeedEnabled) {
      if (lastElementsKey !== "__live__") {
        Array.from(screenEl.querySelectorAll(".cni-el")).forEach((node) => node.remove());
        lastElementsKey = "__live__";
      }
      updateLiveCanvasVisibility();
      return;
    }

    if (!elements.length) {
      if (lastElementsKey !== "") {
        Array.from(screenEl.querySelectorAll(".cni-el")).forEach((node) => node.remove());
        lastElementsKey = "";
      }
      placeholderEl.classList.remove("hidden");
      placeholderEl.textContent = state.connected ? "NO DISPLAY TEXT" : "WAITING FOR DCS C-130J…";
      updateLiveCanvasVisibility();
      return;
    }
    placeholderEl.classList.add("hidden");

    // Skip tearing down and recreating identical CNI-MU text nodes on 20 Hz AP-only updates.
    const nextElementsKey = JSON.stringify(elements);
    if (nextElementsKey === lastElementsKey) {
      updateLiveCanvasVisibility();
      return;
    }
    lastElementsKey = nextElementsKey;

    Array.from(screenEl.querySelectorAll(".cni-el")).forEach((node) => node.remove());

    const fragment = document.createDocumentFragment();
    for (const el of elements) {
      if (!el.text) continue;

      const span = document.createElement("span");
      span.className = "cni-el";
      span.textContent = formatCniDisplayText(el.text);

      // Alignment & typography classes derived from CNI_MU/definitions.lua schema.
      const alignClass = `align-${(el.align || "Left").toLowerCase()}`;
      span.classList.add(alignClass);
      const fontClass =
        el.font === "small0"
          ? "font-small0"
          : el.font === "small"
            ? "font-small"
            : "font-large";
      span.classList.add(fontClass);
      if (el.invert) {
        span.classList.add("inverted");
      }

      // Apply normalized [0..1] screen coordinates.
      span.style.left = `${(el.x * 100).toFixed(3)}%`;
      span.style.top = `${(el.y * 100).toFixed(3)}%`;

      // Non-deterministic toggles stay tappable with an out-of-flow "?".
      // Concretely proven toggles are locked and have no "?".
      if (el.group_id) {
        const isUnproven = el.toggle_state === "unproven";
        span.classList.add(isUnproven ? "toggle-unproven" : "toggle-proven");
        if (isUnproven && el.show_q) {
          span.classList.add("toggle-has-q");
          const qSide = el.q_side || (el.x >= 0.5 ? "left" : "right");
          span.classList.add(qSide === "left" ? "toggle-q-left" : "toggle-q-right");
        }
        if (isUnproven && el.user_tapped) {
          span.classList.add("toggle-user-set");
        }
        span.dataset.groupId = el.group_id;
        span.dataset.optionIdx = String(el.option_idx ?? 0);
        span.dataset.guid = el.guid;

        if (isUnproven) {
          span.addEventListener("pointerdown", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            calibrateOption(el.group_id, Number(el.option_idx ?? 0), el.guid);
          });
        }
      }

      fragment.appendChild(span);
    }

    screenEl.appendChild(fragment);
    updateLiveCanvasVisibility();
  }

  /**
   * Open (or reopen) the WebSocket connection to the FastAPI backend.
   */
  function connect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }

    ws = new WebSocket(getWsUrl());

    ws.addEventListener("open", () => {
      updateConnectionUi(true, false, "");
      sendMsg({ type: "select_seat", seat: activeSeat });
    });

    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "state") {
          renderScreen(msg);
        }
      } catch (_err) {
        // Ignore malformed packets.
      }
    });

    ws.addEventListener("close", () => {
      updateConnectionUi(false, false, "");
      reconnectTimer = setTimeout(connect, 1500);
    });

    ws.addEventListener("error", () => {
      if (ws) ws.close();
    });
  }

  /**
   * Wire momentary press/release handlers to all hardware buttons.
   * Uses pointer capture so sliding a finger off a key still sends release.
   */
  function bindHardwareKeys() {
    const buttons = document.querySelectorAll("[data-key]");
    for (const btn of buttons) {
      const key = btn.dataset.key;
      let isDown = false;

      const release = (ev) => {
        if (!isDown) return;
        isDown = false;
        btn.classList.remove("pressed");
        if (ev && btn.hasPointerCapture && btn.hasPointerCapture(ev.pointerId)) {
          btn.releasePointerCapture(ev.pointerId);
        }
        sendMsg({ type: "key", seat: activeSeat, key, action: "release" });
      };

      btn.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (isDown) return;
        isDown = true;
        btn.classList.add("pressed");
        if (btn.setPointerCapture) {
          btn.setPointerCapture(ev.pointerId);
        }
        sendMsg({ type: "key", seat: activeSeat, key, action: "press" });
      });

      btn.addEventListener("pointerup", release);
      btn.addEventListener("pointercancel", release);
      btn.addEventListener("lostpointercapture", release);
    }
  }

  // Seat switcher tabs.
  for (const btn of seatButtons) {
    btn.addEventListener("click", () => {
      const seat = btn.dataset.seat;
      if (!seat || seat === activeSeat) return;
      activeSeat = seat;
      seatButtons.forEach((b) => b.classList.toggle("active", b === btn));
      sendMsg({ type: "select_seat", seat });
      liveFeedHasFrame = false;
      pendingBlob = null;
      lastElementsKey = null;
      updateLiveCanvasVisibility(true);
      if (streamWs && streamWs.readyState === WebSocket.OPEN) {
        streamWs.send(JSON.stringify({ type: "select_seat", seat }));
      }
    });
  }

  // Reset manual toggle guesses on the active page back to aircraft defaults.
  resetPageBtn.addEventListener("click", () => {
    if (!latestState || !latestState.page_id) return;
    sendMsg({
      type: "reset_calibration",
      seat: activeSeat,
      page_id: latestState.page_id,
    });
  });

  /**
   * Swap the horizontal placement of the display panel and keypad panel.
   * @param {boolean} swapped True to place keypad on the left and display on the right.
   * @param {boolean} [persist=true] Whether to save the preference to localStorage.
   */
  function setPanelsSwapped(swapped, persist = true) {
    if (!workspaceEl) return;
    workspaceEl.classList.toggle("swapped", swapped);
    for (const btn of swapButtons) {
      btn.setAttribute("aria-pressed", String(swapped));
    }
    if (persist) {
      try {
        localStorage.setItem(SWAP_STORAGE_KEY, swapped ? "1" : "0");
      } catch (_err) {
        // Ignore storage errors in restricted browsing modes.
      }
    }
  }

  // Restore saved panel orientation before connecting.
  try {
    setPanelsSwapped(localStorage.getItem(SWAP_STORAGE_KEY) === "1", false);
  } catch (_err) {
    setPanelsSwapped(false, false);
  }

  // Toggle panel orientation from either corner swap button.
  for (const btn of swapButtons) {
    btn.addEventListener("click", () => {
      const currentlySwapped = Boolean(workspaceEl && workspaceEl.classList.contains("swapped"));
      setPanelsSwapped(!currentlySwapped);
    });
  }

  /**
   * Show or hide the Autopilot/AFCS strip above the CNI-MU panel.
   * @param {boolean} visible True to display the AP strip.
   * @param {boolean} [persist=true] Whether to save the toggle state in localStorage.
   */
  function setApVisible(visible, persist = true) {
    if (stackEl) {
      stackEl.classList.toggle("ap-hidden", !visible);
    }
    if (toggleApBtn) {
      toggleApBtn.classList.toggle("active-toggle", visible);
      toggleApBtn.setAttribute("aria-pressed", String(visible));
    }
    if (persist) {
      try {
        localStorage.setItem(AP_VISIBLE_STORAGE_KEY, visible ? "1" : "0");
      } catch (_err) {
        // Ignore storage errors in restricted browsing modes.
      }
    }
    // Recompute live viewport LSK alignment after panel height changes.
    requestAnimationFrame(() => updateLiveCanvasVisibility(true));
  }

  try {
    const savedAp = localStorage.getItem(AP_VISIBLE_STORAGE_KEY);
    setApVisible(savedAp === null ? true : savedAp === "1", false);
  } catch (_err) {
    setApVisible(true, false);
  }

  if (toggleApBtn) {
    toggleApBtn.addEventListener("click", () => {
      const currentlyHidden = Boolean(stackEl && stackEl.classList.contains("ap-hidden"));
      setApVisible(currentlyHidden);
    });
  }

  // Keep live LSK button alignment locked to the letterboxed image on resize.
  window.addEventListener("resize", () => updateLiveCanvasVisibility(true));
  if (typeof ResizeObserver === "function" && screenEl) {
    new ResizeObserver(() => updateLiveCanvasVisibility(true)).observe(screenEl);
  }

  if (window.GlassPadAP && typeof window.GlassPadAP.init === "function") {
    window.GlassPadAP.init({ sendMsg, getSeat: () => activeSeat });
  }

  bindHardwareKeys();
  connect();
})();
