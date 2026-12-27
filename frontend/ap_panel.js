/*
 * DCS GlassPad — C-130J Autopilot (REF/MODE), Heading/Course, and AFCS Panel.
 * Provides reusable knurled inertia thumbwheels (vertical/horizontal, infinite,
 * soft-stopped, and bounded with center detent), momentary mode/sync buttons,
 * magnetic AFCS engage toggles, and live PFD/HUD/REF/annunciator rendering.
 */

(() => {
  const REF_MODES = ["HP", "RAD_ALT", "IAS", "FPA", "MINS"];
  // Vertical center percentages for the 5 equal REF selector rows.
  const REF_POSITIONS = {
    HP: 10,
    RAD_ALT: 30,
    IAS: 50,
    FPA: 70,
    MINS: 90,
  };
  const MODE_KEYS = ["alt", "sel", "hdg", "nav", "appr", "vs", "ias", "caps", "at"];
  const ANNUN_KEYS = [
    "ap_on", "ap_dsng", "ptch_off", "lat_off",
    "nav_arm", "nav_capt", "gs_arm", "gs_capt",
    "go_arnd", "back_loc", "cat2_arm", "cat2",
  ];

  // Exponential decay rate for coasting thumbwheel inertia (higher stops sooner).
  const INERTIA_FRICTION = 5.2;
  const MIN_FLICK_VEL_PX_S = 90;
  const STOP_VEL_PX_S = 18;
  const FLUSH_INTERVAL_MS = 40;
  const BOUNDED_SETTLE_MS = 300;

  /**
   * Reusable knurled scroll-wheel controller with pointer inertia and rate-matched DCS flushing.
   */
  class ThumbWheel {
    /**
     * @param {HTMLElement} el Root ``.thumbwheel`` DOM element containing ``.tw-drum``.
     * @param {object} opts Wheel physics and protocol configuration.
     * @param {"vertical"|"horizontal"} opts.orientation Drag axis.
     * @param {"discrete"|"float"|"bounded"} opts.mode DCS dispatch model.
     * @param {boolean} [opts.invertDrag=false] Invert positive drag direction (e.g. AFCS PITCH DN-top/UP-bottom).
     * @param {number} [opts.pxPerStep=18] Pixels of travel per logical detent tick.
     * @param {number} [opts.stepScale=0.10] Float delta emitted per detent tick (``float``/``bounded``).
     * @param {[number, number]} [opts.bounds=[-1, 1]] Value clamp range for ``bounded`` mode.
     * @param {number} [opts.centerDetent=0.035] Sticky deadzone around 0 for ``bounded`` mode.
     * @param {number} [opts.flushIntervalMs=40] Minimum ms between outbound DCS wheel updates.
     * @param {number} [opts.fullTravelPx=0] Drag distance across full ``bounded`` range (0 = auto).
     * @param {(payload: { delta?: number, count?: number }) => void} opts.onEmit Callback sending wheel motion to backend.
     * @param {(dir: number) => boolean} [opts.isAtSoftLimit] Returns true if live DCS value hit its min/max stop.
     * @param {(value: number) => void} [opts.onLocalValue] Optional hook called as local bounded/pitch value updates.
     */
    constructor(el, opts) {
      this.el = el;
      this.drumEl = el.querySelector(".tw-drum");
      this.orientation = opts.orientation;
      this.mode = opts.mode;
      this.invertDrag = Boolean(opts.invertDrag);
      this.pxPerStep = opts.pxPerStep || 18;
      this.stepScale = opts.stepScale || 0.1;
      this.minVal = opts.bounds ? opts.bounds[0] : -1;
      this.maxVal = opts.bounds ? opts.bounds[1] : 1;
      this.centerDetent = opts.centerDetent || 0;
      this.flushIntervalMs = opts.flushIntervalMs || FLUSH_INTERVAL_MS;
      this.fullTravelPx = opts.fullTravelPx || 0;
      this.onEmit = opts.onEmit;
      this.isAtSoftLimit = opts.isAtSoftLimit || null;
      this.onLocalValue = opts.onLocalValue || null;

      this.visualOffsetPx = 0;
      this.accumPx = 0;
      this.pendingTicks = 0;
      this.pendingFloat = 0;
      this.boundedValue = 0;
      this.boundedDirty = false;

      this.dragging = false;
      this.activePointerId = null;
      this.lastPos = 0;
      this.lastMoveTime = 0;
      this.velocityPxS = 0;
      this.rafId = 0;
      this.lastFrameTime = 0;
      this.lastFlushTime = 0;
      this.flushTimer = 0;
      this.ignoreDcsUntil = 0;
      this.cachedSpanPx = 0;

      this._bindEvents();
      this._paintDrum();
    }

    /**
     * Return true while the user holds, coasts, flushes, or settles this wheel.
     * During this window, browser-local input owns the visual wheel and readout.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     * @returns {boolean} True when incoming DCS telemetry should be deferred.
     */
    isUserActive(nowMs = performance.now()) {
      return (
        this.dragging ||
        Boolean(this.rafId) ||
        Boolean(this.flushTimer) ||
        nowMs < this.ignoreDcsUntil
      );
    }

    /**
     * Immediately snap a bounded wheel to a local value (e.g. pressing CENTER)
     * and hold that value until DCS finishes applying the command.
     * @param {number} val Target value in ``[minVal, maxVal]``.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     */
    setLocalBoundedValue(val, nowMs = performance.now()) {
      if (this.mode !== "bounded") return;
      this._stopInertia();
      const clamped = Math.max(this.minVal, Math.min(this.maxVal, Number(val) || 0));
      this.boundedValue = clamped;
      this.boundedDirty = false;
      this.ignoreDcsUntil = nowMs + BOUNDED_SETTLE_MS;
      if (this.onLocalValue) this.onLocalValue(this.boundedValue);
      this._paintDrum();
    }

    /**
     * Attach pointer-drag and mouse-wheel listeners to the wheel track.
     */
    _bindEvents() {
      this.el.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        // Touch-to-brake: stop any coasting motion immediately without triggering pushes.
        this._stopInertia();
        this.dragging = true;
        this.activePointerId = ev.pointerId;
        this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
        this.lastPos = this._axisCoord(ev);
        this.lastMoveTime = performance.now();
        this.velocityPxS = 0;
        this.el.classList.add("active");
        if (this.el.setPointerCapture) {
          this.el.setPointerCapture(ev.pointerId);
        }
      });

      this.el.addEventListener("pointermove", (ev) => {
        if (!this.dragging || ev.pointerId !== this.activePointerId) return;
        ev.preventDefault();
        const now = performance.now();
        const pos = this._axisCoord(ev);
        const rawDeltaPx = pos - this.lastPos;
        const dtSec = Math.max(0.001, (now - this.lastMoveTime) / 1000);
        this.lastPos = pos;
        this.lastMoveTime = now;

        // EWMA smoothing keeps flick inertia steady across variable touch report rates.
        const instVel = rawDeltaPx / dtSec;
        this.velocityPxS = this.velocityPxS * 0.65 + instVel * 0.35;

        this._applyVisualDelta(rawDeltaPx, now);
      });

      const endDrag = (ev) => {
        if (!this.dragging || (ev && ev.pointerId !== this.activePointerId)) return;
        this.dragging = false;
        this.el.classList.remove("active");
        if (ev && this.el.hasPointerCapture && this.el.hasPointerCapture(ev.pointerId)) {
          this.el.releasePointerCapture(ev.pointerId);
        }
        this.activePointerId = null;

        const now = performance.now();
        // If finger paused >60 ms before lifting, treat as a precise stop rather than a flick.
        const idleMs = now - this.lastMoveTime;
        if (idleMs > 60 || Math.abs(this.velocityPxS) < MIN_FLICK_VEL_PX_S) {
          this.velocityPxS = 0;
          this._flushFinal(now);
          return;
        }
        this._flushPending(true, now);
        this.lastFrameTime = now;
        this.rafId = requestAnimationFrame((t) => this._stepInertia(t));
      };

      this.el.addEventListener("pointerup", endDrag);
      this.el.addEventListener("pointercancel", endDrag);
      this.el.addEventListener("lostpointercapture", endDrag);

      // Desktop mouse-wheel support: one notch emits one crisp logical detent.
      this.el.addEventListener(
        "wheel",
        (ev) => {
          ev.preventDefault();
          this._stopInertia();
          const mag = Math.abs(ev.deltaY) >= Math.abs(ev.deltaX) ? ev.deltaY : ev.deltaX;
          if (!mag) return;
          const notchDir = mag < 0 ? -1 : 1;
          const stepPx = notchDir * this.pxPerStep;
          const now = performance.now();
          if (!this.cachedSpanPx) {
            this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
          }
          this._applyVisualDelta(stepPx, now);
          this._flushFinal(now);
        },
        { passive: false }
      );
    }

    /**
     * Extract pointer coordinate along this wheel's active drag axis.
     * @param {PointerEvent} ev Pointer event.
     * @returns {number} Coordinate in CSS pixels.
     */
    _axisCoord(ev) {
      return this.orientation === "vertical" ? ev.clientY : ev.clientX;
    }

    /**
     * Convert raw pixel drag motion into logical steps / float deltas / bounded positions.
     * @param {number} rawDeltaPx Signed pixel delta along the track axis.
     * @param {number} nowMs Current ``performance.now()`` timestamp.
     */
    _applyVisualDelta(rawDeltaPx, nowMs) {
      if (!rawDeltaPx) return;
      // For vertical wheels, swiping UP (negative clientY) defaults to INCREASING value
      // unless invertDrag is enabled (e.g. cockpit-true AFCS pitch wheel: UP=DN, DOWN=UP).
      let logicalPx = this.orientation === "vertical" ? -rawDeltaPx : rawDeltaPx;
      if (this.invertDrag) {
        logicalPx = -logicalPx;
      }

      if (this.mode === "bounded") {
        // Use the span cached on pointerdown/wheel to avoid synchronous layout reflow during drag.
        const spanPx = this.cachedSpanPx || 120;
        const travelPx = this.fullTravelPx || Math.max(220, spanPx * 2.0);
        const rawNext = this.boundedValue + (logicalPx / travelPx) * (this.maxVal - this.minVal);
        let next = Math.max(this.minVal, Math.min(this.maxVal, rawNext));
        if (this.centerDetent > 0 && Math.abs(next) <= this.centerDetent) {
          next = 0;
        }
        if (Math.abs(next - this.boundedValue) > 1e-5) {
          this.boundedValue = next;
          this.boundedDirty = true;
          this.visualOffsetPx += rawDeltaPx;
          if (this.onLocalValue) this.onLocalValue(this.boundedValue);
        } else {
          // Stop coasting immediately at hard end stops.
          this.velocityPxS = 0;
        }
        this._paintDrum();
        this._flushPending(false, nowMs);
        return;
      }

      const moveDir = logicalPx > 0 ? 1 : -1;
      if (this.isAtSoftLimit && this.isAtSoftLimit(moveDir)) {
        this.velocityPxS = 0;
        this.accumPx = 0;
        return;
      }

      this.visualOffsetPx += rawDeltaPx;
      this.accumPx += logicalPx;

      if (this.mode === "discrete") {
        const ticks = Math.trunc(this.accumPx / this.pxPerStep);
        if (ticks !== 0) {
          this.accumPx -= ticks * this.pxPerStep;
          this.pendingTicks += ticks;
        }
      } else if (this.mode === "float") {
        const delta = (logicalPx / this.pxPerStep) * this.stepScale;
        this.pendingFloat += delta;
        this.accumPx = 0;
      }

      this._paintDrum();
      this._flushPending(false, nowMs);
    }

    /**
     * Advance coasting inertia for one animation frame.
     * @param {number} nowMs High-resolution timestamp from ``requestAnimationFrame``.
     */
    _stepInertia(nowMs) {
      const dtSec = Math.min(0.05, Math.max(0.001, (nowMs - this.lastFrameTime) / 1000));
      this.lastFrameTime = nowMs;

      const deltaPx = this.velocityPxS * dtSec;
      this.velocityPxS *= Math.exp(-INERTIA_FRICTION * dtSec);
      this._applyVisualDelta(deltaPx, nowMs);

      if (Math.abs(this.velocityPxS) < STOP_VEL_PX_S) {
        this.velocityPxS = 0;
        this.rafId = 0;
        this._flushFinal(nowMs);
        return;
      }
      this.rafId = requestAnimationFrame((t) => this._stepInertia(t));
    }

    /**
     * Send one guaranteed final command when motion stops and start the DCS settle window.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     */
    _flushFinal(nowMs = performance.now()) {
      this.ignoreDcsUntil = nowMs + BOUNDED_SETTLE_MS;
      if (this.mode === "bounded") {
        this.boundedDirty = true;
      }
      this._flushPending(true, nowMs);
    }

    /**
     * Cancel active coasting inertia and flush any pending motion immediately.
     */
    _stopInertia() {
      if (this.rafId) {
        cancelAnimationFrame(this.rafId);
        this.rafId = 0;
      }
      if (this.flushTimer) {
        clearTimeout(this.flushTimer);
        this.flushTimer = 0;
      }
      this.velocityPxS = 0;
      this._flushPending(true);
    }

    /**
     * Flush accumulated wheel motion to DCS at a steady cadence (or immediately when forced).
     * Schedules a trailing flush when throttled so final finger positions never get dropped.
     * @param {boolean} force Send even if ``flushIntervalMs`` has not elapsed.
     * @param {number} [nowMs] Optional timestamp avoiding extra ``performance.now()`` calls.
     */
    _flushPending(force, nowMs = performance.now()) {
      const hasPending =
        (this.mode === "discrete" && this.pendingTicks !== 0) ||
        (this.mode === "float" && Math.abs(this.pendingFloat) >= 1e-4) ||
        (this.mode === "bounded" && this.boundedDirty);

      if (!force) {
        const elapsed = nowMs - this.lastFlushTime;
        if (elapsed < this.flushIntervalMs) {
          if (hasPending && !this.flushTimer) {
            this.flushTimer = setTimeout(() => {
              this.flushTimer = 0;
              this._flushPending(true, performance.now());
            }, Math.max(1, this.flushIntervalMs - elapsed));
          }
          return;
        }
      }

      if (this.flushTimer) {
        clearTimeout(this.flushTimer);
        this.flushTimer = 0;
      }

      if (this.mode === "discrete") {
        if (this.pendingTicks === 0) return;
        let remaining = this.pendingTicks;
        this.pendingTicks = 0;
        // Clamp each UDP burst to 15 ticks (matching Lua drainCommands safety cap).
        while (remaining !== 0) {
          const batch = remaining > 0 ? Math.min(15, remaining) : Math.max(-15, remaining);
          this.onEmit({ count: batch });
          remaining -= batch;
        }
        this.lastFlushTime = nowMs;
      } else if (this.mode === "float") {
        if (Math.abs(this.pendingFloat) < 1e-4) return;
        const val = this.pendingFloat;
        this.pendingFloat = 0;
        this.onEmit({ delta: Number(val.toFixed(4)) });
        this.lastFlushTime = nowMs;
      } else if (this.mode === "bounded") {
        if (!this.boundedDirty) return;
        this.boundedDirty = false;
        this.onEmit({ delta: Number(this.boundedValue.toFixed(4)) });
        this.lastFlushTime = nowMs;
      }
    }

    /**
     * Reconcile a bounded wheel's position against authoritative DCS draw-arg telemetry.
     * Suppressed while dragging, coasting, or inside the short post-release settle window.
     * @param {number} val Live DCS value in ``[minVal, maxVal]``.
     */
    syncFromDcs(val) {
      if (this.mode !== "bounded") return;
      if (this.isUserActive()) return;
      const clamped = Math.max(this.minVal, Math.min(this.maxVal, Number(val) || 0));
      this.boundedValue = clamped;
      this._paintDrum();
    }

    /**
     * Update CSS custom properties driving the visual knurled drum ridges and detent marker.
     */
    _paintDrum() {
      if (!this.drumEl) return;
      const modOffset = ((this.visualOffsetPx % 10) + 10) % 10;
      this.drumEl.style.setProperty("--wheel-offset", `${modOffset.toFixed(2)}px`);
      if (this.mode === "bounded") {
        const pct = ((this.boundedValue - this.minVal) / (this.maxVal - this.minVal)) * 100;
        this.el.style.setProperty("--wheel-pos", `${pct.toFixed(2)}%`);
      }
    }
  }

  let sendMsgFn = null;
  let getSeatFn = () => "pilot";
  let latestAp = null;
  let initialized = false;
  const wheels = {};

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
    const numEl = byId("ap-turn-num");
    const leftEl = byId("ap-turn-left");
    const rightEl = byId("ap-turn-right");
    const deg = connected ? Math.round((Number(val) || 0) * 35) : 0;

    setTextIfChanged(numEl, String(Math.abs(deg)));
    if (leftEl) leftEl.classList.toggle("lit", connected && deg < 0);
    if (rightEl) rightEl.classList.toggle("lit", connected && deg > 0);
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
   * @param {{ delta?: number, count?: number }} payload Motion payload.
   */
  function emitWheel(wheel, payload) {
    if (!sendMsgFn) return;
    sendMsgFn({
      type: "ap_wheel",
      seat: getSeatFn(),
      wheel,
      delta: payload.delta || 0,
      count: payload.count || 0,
    });
  }

  /**
   * Bind momentary press/release handlers for all ``[data-ap-btn]`` controls.
   */
  function bindButtons() {
    const buttons = document.querySelectorAll("[data-ap-btn]");
    for (const btn of buttons) {
      const control = btn.dataset.apBtn;
      let isDown = false;

      const release = (ev) => {
        if (!isDown) return;
        isDown = false;
        btn.classList.remove("pressed");
        if (ev && btn.hasPointerCapture && btn.hasPointerCapture(ev.pointerId)) {
          btn.releasePointerCapture(ev.pointerId);
        }
        if (sendMsgFn) {
          sendMsgFn({ type: "ap_button", seat: getSeatFn(), control, action: "release" });
        }
      };

      btn.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (isDown) return;
        if (control === "afcs_turn_ctr" && wheels.afcs_turn) {
          wheels.afcs_turn.setLocalBoundedValue(0);
        }
        isDown = true;
        btn.classList.add("pressed");
        if (btn.setPointerCapture) btn.setPointerCapture(ev.pointerId);
        if (sendMsgFn) {
          sendMsgFn({ type: "ap_button", seat: getSeatFn(), control, action: "press" });
        }
      });

      btn.addEventListener("pointerup", release);
      btn.addEventListener("pointercancel", release);
      btn.addEventListener("lostpointercapture", release);
    }
  }

  /**
   * Bind the 5 REF SELECT mode pills and the Pilot/Copilot AFCS magnetic engage toggles.
   */
  function bindSwitches() {
    for (const btn of document.querySelectorAll("[data-ref-mode]")) {
      btn.addEventListener("click", () => {
        if (!sendMsgFn) return;
        sendMsgFn({
          type: "ap_switch",
          seat: getSeatFn(),
          control: "ref_select",
          value: btn.dataset.refMode,
        });
      });
    }

    for (const btn of document.querySelectorAll("[data-afcs-eng]")) {
      btn.addEventListener("click", () => {
        if (!sendMsgFn) return;
        const side = btn.dataset.afcsEng;
        const key = side === "copilot" ? "eng_cp" : "eng_p";
        const currentlyEngaged = Boolean(latestAp && latestAp.afcs && latestAp.afcs[key]);
        sendMsgFn({
          type: "ap_switch",
          seat: getSeatFn(),
          control: side === "copilot" ? "afcs_eng_cp" : "afcs_eng_p",
          value: !currentlyEngaged,
        });
      });
    }
  }

  /**
   * Instantiate all 7 inertia thumbwheels for REF, ALT, BARO, HDG, CRS, AFCS PITCH, and TURN.
   */
  function initWheels() {
    const configs = [
      {
        id: "tw-ref-set",
        key: "ref_set",
        orientation: "vertical",
        mode: "discrete",
        pxPerStep: 16,
      },
      {
        id: "tw-alt-sel",
        key: "alt_sel",
        orientation: "vertical",
        mode: "discrete",
        pxPerStep: 14,
        isAtSoftLimit: (dir) => isSoftLimitReached("alt_sel", dir),
      },
      {
        id: "tw-baro",
        key: "baro",
        orientation: "vertical",
        mode: "discrete",
        pxPerStep: 16,
        isAtSoftLimit: (dir) => isSoftLimitReached("baro", dir),
      },
      {
        id: "tw-hdg",
        key: "hdg",
        orientation: "horizontal",
        mode: "discrete",
        pxPerStep: 12,
        flushIntervalMs: 16,
      },
      {
        id: "tw-crs",
        key: "crs",
        orientation: "horizontal",
        mode: "discrete",
        pxPerStep: 12,
        flushIntervalMs: 16,
      },
      {
        id: "tw-afcs-pitch",
        key: "afcs_pitch",
        orientation: "vertical",
        mode: "float",
        // Match real C-130J AFCS thumbwheel: top = DN, bottom = UP.
        invertDrag: true,
        pxPerStep: 14,
        stepScale: 0.05,
        flushIntervalMs: 16,
      },
      {
        id: "tw-afcs-turn",
        key: "afcs_turn",
        orientation: "horizontal",
        mode: "bounded",
        bounds: [-1, 1],
        // No center detent: dedicated CENTER button handles exact centering.
        centerDetent: 0,
        // Match DCS's per-frame polling (60 Hz) with ~3.5 px/deg drag travel.
        flushIntervalMs: 16,
        fullTravelPx: 245,
        pxPerStep: 7,
        onLocalValue: (val) => {
          updateTurnReadout(val, true);
        },
      },
    ];

    for (const cfg of configs) {
      const el = byId(cfg.id);
      if (!el) continue;
      wheels[cfg.key] = new ThumbWheel(el, {
        orientation: cfg.orientation,
        mode: cfg.mode,
        invertDrag: cfg.invertDrag,
        pxPerStep: cfg.pxPerStep,
        stepScale: cfg.stepScale,
        bounds: cfg.bounds,
        centerDetent: cfg.centerDetent,
        flushIntervalMs: cfg.flushIntervalMs,
        fullTravelPx: cfg.fullTravelPx,
        isAtSoftLimit: cfg.isAtSoftLimit,
        onLocalValue: cfg.onLocalValue,
        onEmit: (payload) => emitWheel(cfg.key, payload),
      });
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
    bindButtons();
    bindSwitches();
    initWheels();
    window.addEventListener("resize", () => {
      for (const w of Object.values(wheels)) {
        w.cachedSpanPx = 0;
      }
    });
  }

  /**
   * Update all Autopilot, REF/MODE, HDG/CRS, AFCS readouts, lights, and bounded wheel positions.
   * @param {object|null|undefined} ap Normalized ``state.ap`` object from backend.
   * @param {boolean} connected True when DCS telemetry is live.
   */
  function render(ap, connected) {
    latestAp = ap || null;
    if (!ap) return;

    const refMode = ap.ref_mode || "NONE";
    const hasRefSelection = connected && REF_MODES.includes(refMode);
    for (const btn of document.querySelectorAll("[data-ref-mode]")) {
      btn.classList.toggle("active", hasRefSelection && btn.dataset.refMode === refMode);
    }
    const refKnobEl = byId("ap-ref-knob");
    if (refKnobEl) {
      refKnobEl.classList.toggle("has-selection", hasRefSelection);
      if (hasRefSelection) {
        refKnobEl.style.setProperty("--ref-pos", `${REF_POSITIONS[refMode]}%`);
      }
    }

    const refValEl = byId("ap-ref-value");
    setTextIfChanged(refValEl, connected && ap.ref_value ? ap.ref_value : "-----");

    const altEl = byId("ap-alt-readout");
    setTextIfChanged(altEl, connected && ap.alt_sel ? ap.alt_sel : "-----");

    const baroEl = byId("ap-baro-readout");
    setTextIfChanged(baroEl, connected && ap.baro ? ap.baro : "----");

    const hdgEl = byId("ap-hdg-readout");
    setTextIfChanged(hdgEl, connected && ap.hdg_sel ? ap.hdg_sel : "---");

    const crsEl = byId("ap-crs-readout");
    setTextIfChanged(crsEl, connected && ap.crs_sel ? ap.crs_sel : "---");
    const cdiBadgeEl = byId("ap-cdi-src");
    const crsWrapEl = byId("ap-crs-group");
    const isInav = Boolean(ap.cdi_src && ap.cdi_src.toUpperCase().startsWith("INAV"));
    setTextIfChanged(cdiBadgeEl, connected ? formatCdiSource(ap.cdi_src) : "COURSE");
    if (crsWrapEl) {
      crsWrapEl.classList.toggle("inav-locked", connected && isInav);
    }

    // Master Warning / Caution and 9 MODE lights.
    const ml = ap.mode_lights || {};
    const warnBtn = byId("ap-btn-warn");
    const cautBtn = byId("ap-btn-caut");
    if (warnBtn) warnBtn.classList.toggle("lit-red", connected && (ml.warn || 0) > 0.2);
    if (cautBtn) cautBtn.classList.toggle("lit-amber", connected && (ml.caut || 0) > 0.2);
    for (const k of MODE_KEYS) {
      const el = byId(`ap-mode-${k}`);
      if (el) el.classList.toggle("lit-on", connected && (ml[k] || 0) > 0.2);
    }

    // 12 AP Mode Annunciator lights.
    const annun = ap.annun || {};
    for (const k of ANNUN_KEYS) {
      const el = byId(`ap-annun-${k}`);
      if (el) el.classList.toggle("lit", connected && (annun[k] || 0) > 0.2);
    }

    // AFCS engage switches, axis disengage lights, and bounded turn knob.
    const afcs = ap.afcs || {};
    const engP = byId("afcs-eng-p");
    const engCp = byId("afcs-eng-cp");
    if (engP) engP.classList.toggle("engaged", connected && Boolean(afcs.eng_p));
    if (engCp) engCp.classList.toggle("engaged", connected && Boolean(afcs.eng_cp));

    const pitchOff = byId("afcs-pitch-off");
    const latOff = byId("afcs-lat-off");
    if (pitchOff) pitchOff.classList.toggle("lit-off", connected && (afcs.pitch_off || 0) > 0.2);
    if (latOff) latOff.classList.toggle("lit-off", connected && (afcs.lat_off || 0) > 0.2);

    const turnVal = Number(afcs.turn) || 0;
    if (wheels.afcs_turn) {
      if (!wheels.afcs_turn.isUserActive()) {
        wheels.afcs_turn.syncFromDcs(turnVal);
        updateTurnReadout(turnVal, connected);
      }
    }
  }

  window.GlassPadAP = { init, render };
})();
