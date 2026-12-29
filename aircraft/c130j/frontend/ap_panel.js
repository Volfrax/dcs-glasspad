/*
 * DCS GlassPad — C-130J Autopilot (REF/MODE), Heading/Course, and AFCS Panel.
 * Uses shared knurled inertia thumbwheels (vertical/horizontal, infinite,
 * soft-stopped, and bounded with center detent), momentary mode/sync buttons,
 * magnetic AFCS engage toggles, and live PFD/HUD/REF/annunciator rendering.
 */

const c130AutopilotPanel = (() => {
  const REF_MODES = ["HP", "RAD_ALT", "IAS", "FPA", "MINS"];
  const MODE_KEYS = ["alt", "sel", "hdg", "nav", "appr", "vs", "ias", "caps", "at"];
  const ANNUN_KEYS = [
    "ap_on", "ap_dsng", "ptch_off", "lat_off",
    "nav_arm", "nav_capt", "gs_arm", "gs_capt",
    "go_arnd", "back_loc", "cat2_arm", "cat2",
  ];

  const HSI_HIDE_DELAY_MS = 1000;
  const HSI_CX = 200;
  const HSI_CY = 206;
  const HSI_R = 128;
  const HSI_LABEL_R = 94;
  /** @type {Array<[number, string]>} */
  const HSI_CARDINALS = [
    [0, "N"], [30, "3"], [60, "6"], [90, "E"],
    [120, "12"], [150, "15"], [180, "S"], [210, "21"],
    [240, "24"], [270, "W"], [300, "30"], [330, "33"],
  ];
  const SVG_NS = "http://www.w3.org/2000/svg";

  if (!window.GlassPad.controls) throw new Error("Load controls.js before ap_panel.js");
  const {mount} = window.GlassPad.controls;
  /** @type {Map<string, MountedControl>} */
  const instruments = new Map();
  /** @type {(msg: object) => void} */
  let sendMsgFn;
  let getSeatFn = () => "pilot";
  /** @type {C130Autopilot | null} */
  let latestAp = null;
  let lastConnected = false;
  let initialized = false;
  let hsiVisible = false;
  let hsiHideTimer = 0;
  let lastHsiRenderKey = "";
  /** @type {Array<{deg: number, el: SVGElement}>} */
  const hsiLabelNodes = [];
  /** @type {Record<string, MountedWheel>} */
  const wheels = {};

  /**
   * @param {string} id Registered control ID.
   * @returns {MountedControl} Handle bound during panel initialization.
   * @throws {Error} When the panel template is missing the control.
   */
  function instrument(id) {
    const handle = instruments.get(id);
    if (!handle) throw new Error("Missing panel control " + id);
    return handle;
  }

  /**
   * Read an element by ID safely so missing optional markup never throws.
   * @param {string} id DOM element ID.
   * @returns {HTMLElement|null} Matching element or null.
   */
  function byId(id) {
    return document.getElementById(id);
  }

  /**
   * Update an element's text only when it actually changes to avoid 20 Hz DOM churn.
   * @param {HTMLElement|null} el Target text element.
   * @param {string} text Next text content.
   */
  function setTextIfChanged(el, text) {
    if (el && el.textContent !== text) {
      el.textContent = text;
    }
  }

  /**
   * Update the AFCS TURN bank-angle readout from normalized draw arg ``[-1..+1]``.
   * Manual p. 22: travel limit corresponds to linear ±35° commanded bank.
   * Shows pure right-aligned 7-segment digits flanked by left/right triangle arrow lamps.
   * @param {number} val Normalized turn-knob position.
   * @param {boolean} [connected=true] Whether DCS telemetry is currently live.
   */
  function updateTurnReadout(val, connected = true) {
    const deg = connected ? Math.round((Number(val) || 0) * 35) : 0;
    instrument("ap-turn-num").setState({text: Math.abs(deg)});
    instrument("ap-turn-left").setState({lit: connected && deg < 0});
    instrument("ap-turn-right").setState({lit: connected && deg > 0});
  }

  /**
   * Format a compact CDI source badge for the COURSE wheel header.
   * @param {string|null} src Raw PFD CDI source (e.g. ``"INAV_1"``, ``"TAC_1"``, ``"VOR_1"``).
   * @returns {string} Short display label.
   */
  function formatCdiSource(src) {
    if (!src) return "COURSE";
    return src.replace("_", " ").toUpperCase();
  }

  /**
   * Parse an optional telemetry readout into a finite number without coercing blank/null to 0.
   * @param {unknown} raw Raw telemetry value from backend ``state.ap``.
   * @returns {number} Finite numeric value, or ``NaN`` when unavailable.
   */
  function parseOptionalNumber(raw) {
    if (raw === null || raw === undefined) return NaN;
    const text = String(raw).trim();
    if (!text) return NaN;
    const num = Number(text);
    return Number.isFinite(num) ? num : NaN;
  }

  /**
   * Return whether the active ``ALT SEL`` or ``BARO`` readout has reached its DCS limit.
   * @param {"alt_sel"|"baro"} kind Soft-limited encoder key.
   * @param {number} dir Step direction (``+1`` or ``-1``).
   * @returns {boolean} True when stepping further would exceed aircraft limits.
   */
  function isSoftLimitReached(kind, dir) {
    if (!latestAp) return false;
    if (kind === "alt_sel") {
      const alt = parseOptionalNumber(latestAp.alt_sel);
      if (!Number.isFinite(alt)) return false;
      return (dir < 0 && alt <= 0) || (dir > 0 && alt >= 50000);
    }
    if (kind === "baro") {
      const baro = parseOptionalNumber(latestAp.baro);
      if (!Number.isFinite(baro)) return false;
      const isMb = Boolean(latestAp.baro_unit && /MB|HPA/i.test(latestAp.baro_unit));
      if (isMb) {
        return (dir < 0 && baro <= 951) || (dir > 0 && baro >= 1050);
      }
      return (dir < 0 && baro <= 28.1) || (dir > 0 && baro >= 31.0);
    }
    return false;
  }

  /**
   * Send a wheel command message over the shared WebSocket.
   * @param {string} wheel Wheel identifier matching backend ``AP_WHEEL_SPECS``.
   * @param {{ delta?: number, value?: number, count?: number }} payload Motion payload.
   */
  function emitWheel(wheel, payload) {
    if (!sendMsgFn) return;
    // The Lua receiver drains up to 15 encoder steps per command.
    let remaining = payload.count || 0;
    do {
      const count = Math.max(-15, Math.min(15, remaining));
      sendMsgFn({type: "ap_wheel", seat: getSeatFn(), wheel, count, delta: payload.value ?? payload.delta ?? 0});
      remaining -= count;
    } while (remaining);
  }

  /** Bind momentary keys. The TURN center key also brakes the wheel immediately. */
  function bindButtons() {
    for (const el of document.querySelectorAll("[data-ap-btn]")) {
      if (!(el instanceof HTMLElement)) continue;
      const control = el.dataset.apBtn;
      /** @param {"press"|"release"} action Edge sent to the simulator. */
      function dispatch(action) {
        if (control === "afcs_turn_ctr" && action === "press") wheels.afcs_turn.setLocalBoundedValue(0);
        button.setState({state: action === "press" ? "down" : "up"});
        sendMsgFn({type: "ap_button", seat: getSeatFn(), control, action});
      }
      const button = mount(el, {onPress: () => dispatch("press"), onRelease: () => dispatch("release")});
      button.setState({state: "up"});
      if (el.id) instruments.set(el.id, button);
    }
  }

  /** REF and magnetic flaps reflect confirmed positions. Tapping either end toggles a flap. */
  function bindSwitches() {
    const ref = document.querySelector(".ref-vselect");
    if (!(ref instanceof HTMLElement)) throw new Error("Missing REF selector");
    /** @param {number} index Detent confirmed by lifting the finger or activating a label. */
    function selectRef(index) {
      sendMsgFn({type: "ap_switch", seat: getSeatFn(), control: "ref_select", value: REF_MODES[index]});
    }
    instruments.set("ref", mount(ref, {
      onSelect: (index, event) => {
        if (typeof index === "number" && event.type === "click") selectRef(index);
      },
      onRelease: (index, event, cancelled) => {
        if (typeof index === "number" && !cancelled) selectRef(index);
      },
    }));
    for (const el of document.querySelectorAll("[data-afcs-eng]")) {
      if (!(el instanceof HTMLElement)) continue;
      const key = el.dataset.afcsEng === "copilot" ? "eng_cp" : "eng_p";
      instruments.set(key, mount(el, {
        onSelect: (direction, event, swipe) => {
          const value = swipe ? direction === "up" : !latestAp?.afcs?.[key];
          sendMsgFn({type: "ap_switch", seat: getSeatFn(), control: "afcs_" + key, value});
        },
      }));
    }
  }

  /**
   * Create an SVG element with the provided attributes.
   * @param {string} tag SVG tag name.
   * @param {Record<string, string|number>} attrs Attributes to apply.
   * @returns {SVGElement} Created element.
   */
  function createSvgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      el.setAttribute(k, String(v));
    }
    return el;
  }

  /**
   * Build the static HSI compass geometry (fixed 45° ticks, 72 green ticks, 12 upright labels).
   */
  function initHsiOverlay() {
    const fixedGroup = byId("hsi-fixed-ticks");
    if (fixedGroup && !fixedGroup.childNodes.length) {
      // Omit 0° because the white lubber line occupies the 12 o'clock position.
      for (const deg of [45, 90, 135, 180, 225, 270, 315]) {
        const rad = (deg * Math.PI) / 180;
        const sin = Math.sin(rad);
        const cos = Math.cos(rad);
        fixedGroup.appendChild(
          createSvgEl("line", {
            class: "hsi-fixed-tick",
            x1: (HSI_CX + 135 * sin).toFixed(2),
            y1: (HSI_CY - 135 * cos).toFixed(2),
            x2: (HSI_CX + 150 * sin).toFixed(2),
            y2: (HSI_CY - 150 * cos).toFixed(2),
          })
        );
      }
    }

    const ticksGroup = byId("hsi-rose-ticks");
    if (ticksGroup && !ticksGroup.childNodes.length) {
      for (let deg = 0; deg < 360; deg += 5) {
        const isMajor = deg % 10 === 0;
        const rInner = isMajor ? 112 : 119;
        const rad = (deg * Math.PI) / 180;
        const sin = Math.sin(rad);
        const cos = Math.cos(rad);
        ticksGroup.appendChild(
          createSvgEl("line", {
            class: isMajor ? "hsi-tick-major" : "hsi-tick-minor",
            x1: (HSI_CX + rInner * sin).toFixed(2),
            y1: (HSI_CY - rInner * cos).toFixed(2),
            x2: (HSI_CX + HSI_R * sin).toFixed(2),
            y2: (HSI_CY - HSI_R * cos).toFixed(2),
          })
        );
      }
    }

    const labelsGroup = byId("hsi-rose-labels");
    if (labelsGroup && !labelsGroup.childNodes.length) {
      for (const [deg, text] of HSI_CARDINALS) {
        const el = createSvgEl("text", {
          class: "hsi-rose-label",
          x: HSI_CX,
          y: HSI_CY - HSI_LABEL_R,
        });
        el.textContent = text;
        labelsGroup.appendChild(el);
        hsiLabelNodes.push({ deg, el });
      }
    }
  }

  /**
   * Return whether either HEADING or COURSE wheel is currently dragged or coasting.
   * @returns {boolean} True when the HSI compass must stay open.
   */
  function isHsiWheelBusy() {
    return wheels.hdg.isMoving() || wheels.crs.isMoving();
  }

  /**
   * Immediately reveal the HSI compass overlay on #cni-screen and cancel any hide countdown.
   */
  function showHsiOverlay() {
    if (hsiHideTimer) {
      clearTimeout(hsiHideTimer);
      hsiHideTimer = 0;
    }
    const overlay = byId("hsi-overlay");
    if (!overlay) return;
    if (!hsiVisible) {
      hsiVisible = true;
      instrument("hsi-overlay").setState({state: "visible"});
      overlay.setAttribute("aria-hidden", "false");
      lastHsiRenderKey = "";
    }
    renderHsiOverlay(latestAp, lastConnected);
  }

  /**
   * Start the 1-second release delay once both HEADING and COURSE wheels stop moving.
   */
  function scheduleHsiHide() {
    if (hsiHideTimer) {
      clearTimeout(hsiHideTimer);
      hsiHideTimer = 0;
    }
    if (isHsiWheelBusy()) return;
    hsiHideTimer = setTimeout(() => {
      hsiHideTimer = 0;
      if (isHsiWheelBusy()) return;
      const overlay = byId("hsi-overlay");
      hsiVisible = false;
      if (overlay) {
        instrument("hsi-overlay").setState({state: "hidden"});
        overlay.setAttribute("aria-hidden", "true");
      }
    }, HSI_HIDE_DELAY_MS);
  }

  /**
   * Refresh HSI compass rose rotation, upright cardinal positions, heading bug, and course arrow.
   * Skips DOM updates while hidden or when heading/course strings are unchanged.
   * @param {C130Autopilot|null|undefined} ap Normalized ``state.ap`` object from backend.
   * @param {boolean} connected True when DCS telemetry is live.
   */
  function renderHsiOverlay(ap, connected) {
    if (!hsiVisible) return;
    const curNum = connected && ap ? parseOptionalNumber(ap.hdg_cur) : NaN;
    const hasCur = Number.isFinite(curNum);
    const magHdg = hasCur ? ((curNum % 360) + 360) % 360 : 0;
    let curText = "---";
    if (hasCur) {
      let boxDeg = Math.round(magHdg) % 360;
      if (boxDeg === 0) boxDeg = 360;
      curText = String(boxDeg).padStart(3, "0");
    }
    const hdgText = connected && ap && ap.hdg_sel ? ap.hdg_sel : "---";
    const crsText = connected && ap && ap.crs_sel ? ap.crs_sel : "---";
    const curKey = hasCur ? magHdg.toFixed(1) : "---";
    const renderKey = `${curKey}|${hdgText}|${crsText}`;
    if (renderKey === lastHsiRenderKey) return;
    lastHsiRenderKey = renderKey;

    setTextIfChanged(byId("hsi-cur-text"), curText);
    setTextIfChanged(byId("hsi-hdg-text"), hdgText);
    setTextIfChanged(byId("hsi-crs-text"), crsText);

    const hdgNum = parseOptionalNumber(hdgText);
    const crsNum = parseOptionalNumber(crsText);

    const ticksGroup = byId("hsi-rose-ticks");
    if (ticksGroup) {
      ticksGroup.setAttribute("transform", `rotate(${(-magHdg).toFixed(2)} ${HSI_CX} ${HSI_CY})`);
    }

    for (const item of hsiLabelNodes) {
      const rad = ((item.deg - magHdg) * Math.PI) / 180;
      item.el.setAttribute("x", (HSI_CX + HSI_LABEL_R * Math.sin(rad)).toFixed(2));
      item.el.setAttribute("y", (HSI_CY - HSI_LABEL_R * Math.cos(rad)).toFixed(2));
    }

    const hdgBug = byId("hsi-hdg-bug");
    if (hdgBug) {
      if (Number.isFinite(hdgNum)) {
        hdgBug.classList.remove("hidden");
        hdgBug.setAttribute("transform", `rotate(${(hdgNum - magHdg).toFixed(2)} ${HSI_CX} ${HSI_CY})`);
      } else {
        hdgBug.classList.add("hidden");
      }
    }

    const crsArrow = byId("hsi-crs-arrow");
    if (crsArrow) {
      if (Number.isFinite(crsNum)) {
        crsArrow.classList.remove("hidden");
        crsArrow.setAttribute("transform", `rotate(${(crsNum - magHdg).toFixed(2)} ${HSI_CX} ${HSI_CY})`);
      } else {
        crsArrow.classList.add("hidden");
      }
    }
  }

  /**
   * Instantiate all 7 inertia thumbwheels for REF, ALT, BARO, HDG, CRS, AFCS PITCH, and TURN.
   */
  function initWheels() {
    for (const el of document.querySelectorAll('[data-gp-type="scroll_wheel"]')) {
      if (!(el instanceof HTMLElement)) continue;
      const key = el.dataset.gpId;
      if (!key) throw new Error("Missing wheel ID");
      const compass = key === "hdg" || key === "crs";
      const wheel = mount(el, {
        onDelta: payload => emitWheel(key, payload),
        isAtSoftLimit: dir => (key === "alt_sel" || key === "baro") && isSoftLimitReached(key, dir),
        onLocalValue: key === "afcs_turn" ? updateTurnReadout : undefined,
        onInteractStart: compass ? showHsiOverlay : undefined,
        onInteractStop: compass ? scheduleHsiHide : undefined,
      });
      if (!("isMoving" in wheel)) throw new Error("Expected a wheel for " + key);
      wheels[key] = wheel;
    }
  }

  /**
   * Initialize the Autopilot/AFCS strip once on page load.
   * @param {{ sendMsg: (msg: object) => void, getSeat: () => string }} deps Shared WebSocket callbacks.
   */
  function init(deps) {
    if (initialized) return;
    initialized = true;
    sendMsgFn = deps.sendMsg;
    getSeatFn = deps.getSeat;
    for (const el of document.querySelectorAll('.ap-annun, .turn-arrow, [data-gp-type="fixed_display"], #hsi-overlay')) {
      if (el instanceof HTMLElement) instruments.set(el.id, mount(el));
    }
    bindButtons();
    bindSwitches();
    initHsiOverlay();
    initWheels();
  }

  /**
   * Update all Autopilot, REF/MODE, HDG/CRS, AFCS readouts, lights, and bounded wheel positions.
   * @param {C130Autopilot|null|undefined} ap Normalized ``state.ap`` object from backend.
   * @param {boolean} connected True when DCS telemetry is live.
   */
  function render(ap, connected) {
    latestAp = ap || null;
    lastConnected = Boolean(connected);
    if (!ap) {
      renderHsiOverlay(ap, lastConnected);
      return;
    }

    instrument("ref").setState({index: connected ? REF_MODES.indexOf(ap.ref_mode) : -1});
    instrument("ap-ref-value").setState({text: connected && ap.ref_value || "-----"});
    instrument("ap-alt-readout").setState({text: connected && ap.alt_sel || "-----"});
    instrument("ap-baro-readout").setState({text: connected && ap.baro || "----"});
    instrument("ap-hdg-readout").setState({text: connected && ap.hdg_sel || "---"});
    instrument("ap-crs-readout").setState({text: connected && ap.crs_sel || "---"});

    const cdiBadgeEl = byId("ap-cdi-src");
    const crsWrapEl = byId("ap-crs-group");
    const isInav = Boolean(ap.cdi_src && ap.cdi_src.toUpperCase().startsWith("INAV"));
    setTextIfChanged(cdiBadgeEl, connected ? formatCdiSource(ap.cdi_src) : "COURSE");
    if (crsWrapEl) {
      crsWrapEl.classList.toggle("inav-locked", connected && isInav);
    }

    // Master Warning / Caution and 9 MODE lights.
    const ml = ap.mode_lights || {};
    /**
     * @param {string} id Lens ID.
     * @param {number} level Raw simulator intensity.
     */
    function illuminate(id, level) {
      instrument(id).setState({lit: connected && level > 0.2});
    }
    illuminate("ap-btn-warn", ml.warn);
    illuminate("ap-btn-caut", ml.caut);
    for (const k of MODE_KEYS) illuminate("ap-mode-" + k, ml[k]);
    for (const k of ANNUN_KEYS) illuminate("ap-annun-" + k, ap.annun?.[k]);

    const afcs = ap.afcs || {};
    for (const key of /** @type {const} */ (["eng_p", "eng_cp"])) {
      instrument(key).setState({state: connected && afcs[key] ? "up" : "down"});
    }
    illuminate("afcs-pitch-off", afcs.pitch_off);
    illuminate("afcs-lat-off", afcs.lat_off);

    const turnVal = Number(afcs.turn) || 0;
    if (wheels.afcs_turn) {
      if (!wheels.afcs_turn.isUserActive()) {
        wheels.afcs_turn.setState({value: turnVal});
        updateTurnReadout(turnVal, connected);
      }
    }

    renderHsiOverlay(ap, lastConnected);
  }

  return { init, render };
})();
window.GlassPadAP = c130AutopilotPanel;
