/*
 * DCS GlassPad — C-130J CNI-MU frontend controller.
 * Connects over WebSocket to the FastAPI backend, renders aligned CNI-MU screen
 * elements, drives bezel annunciators, forwards momentary key press/release
 * events, and supports direct tap-to-calibrate on unsettled toggle options.
 */

(() => {
  const screenEl = document.getElementById("cni-screen");
  const workspaceEl = document.getElementById("cni-workspace");
  const placeholderEl = document.getElementById("screen-placeholder");
  const connDot = document.getElementById("conn-dot");
  const connLabel = document.getElementById("conn-label");
  const resetPageBtn = document.getElementById("reset-page-btn");
  const seatButtons = Array.from(document.querySelectorAll(".seat-btn"));
  const swapButtons = Array.from(document.querySelectorAll(".swap-btn"));
  const SWAP_STORAGE_KEY = "cni_panels_swapped";

  const ledExec = document.getElementById("led-exec");
  const ledDspy = document.getElementById("led-dspy");
  const ledMsg = document.getElementById("led-msg");
  const ledFail = document.getElementById("led-fail");
  const ledOfst = document.getElementById("led-ofst");

  let ws = null;
  let reconnectTimer = null;
  let activeSeat = "pilot";
  let latestState = null;

  /**
   * Build the WebSocket endpoint URL matching the page origin.
   * @returns {string} WebSocket URL.
   */
  function getWsUrl() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws`;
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
   * In cni_font.dds, ASCII caret ("^") is drawn as the degree symbol ("°").
   * @param {string} rawText Raw text string reported by DCS list_indication().
   * @returns {string} Display-ready string with glyph substitutions applied.
   */
  function formatCniDisplayText(rawText) {
    return rawText.replace(/\^/g, "°");
  }

  /**
   * Render all aligned CNI-MU text elements into the screen container.
   * @param {object} state State payload received from the backend WebSocket.
   */
  function renderScreen(state) {
    latestState = state;
    updateConnectionUi(true, Boolean(state.connected), state.aircraft || "");
    updateLights(state.lights);

    const elements = state.elements || [];

    // Clear previous elements while keeping the placeholder node.
    Array.from(screenEl.querySelectorAll(".cni-el")).forEach((node) => node.remove());

    if (!elements.length) {
      placeholderEl.classList.remove("hidden");
      placeholderEl.textContent = state.connected ? "NO DISPLAY TEXT" : "WAITING FOR DCS C-130J…";
      return;
    }
    placeholderEl.classList.add("hidden");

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

  bindHardwareKeys();
  connect();
})();
