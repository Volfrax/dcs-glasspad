/* GlassPad panel runtime. See docs/UI_PRIMITIVES.md for the markup and event contract. */
(() => {
  "use strict";

  const contacts = new Set(["button", "rocker", "hat_4", "switch_2", "switch_3", "selector"]);
  const outputs = new Set(["lamp", "fixed_display", "screen", "gauge_linear", "gauge_radial", "static_artwork"]);

  /**
   * @param {number} n Input fraction.
   * @returns {number} Fraction within the unit interval.
   */
  const unit = n => Math.max(0, Math.min(1, n));

  /**
   * Mount once after the skin and any explicit hit targets are in the DOM.
   * @param {HTMLElement} el Control root.
   * @param {object} [handlers] Aircraft input callbacks.
   * @param {Function} [handlers.onPress] Initial position and pointer event.
   * @param {Function} [handlers.onSelect] Position, event and optional switch swipe flag.
   * @param {Function} [handlers.onRelease] Last position, event and cancellation flag.
   * @param {Function} [handlers.onDelta] Wheel movement, as described on Wheel.
   * @param {(direction:number)=>boolean} [handlers.isAtSoftLimit] Block motion in this direction.
   * @param {(value:number)=>void} [handlers.onLocalValue] Immediate bounded position.
   * @param {()=>void} [handlers.onInteractStart] Touch or mouse notch.
   * @param {()=>void} [handlers.onInteractStop] End of wheel movement.
   * @returns {Wheel|{el:HTMLElement, setState:Function}} Mounted control.
   */
  function mount(el, handlers = {}) {
    const d = el.dataset;
    const type = d.gpType;
    if (!type || !d.gpId) throw new Error("Missing control type or ID");
    if (type === "scroll_wheel" || type === "continuous_dial") return new Wheel(el, handlers);
    if (!contacts.has(type) && !outputs.has(type)) throw new Error("Unknown control type " + type);

    const count = Number(d.gpCount);
    const circular = d.gpVariant === "circular";
    const start = Number(d.gpStart ?? 0);
    const sweep = Number(d.gpSweep ?? 360);
    const stops = type === "selector" ? [...el.querySelectorAll("[data-gp-index]")] : [];
    const length = Number(d.gpLength);
    if (type === "selector" && (!Number.isInteger(count) || count < 2 || (circular && !(sweep > 0 && sweep <= 360)))) {
      throw new RangeError("Invalid selector geometry");
    }
    let node, lastBrightness;
    if (type === "fixed_display") {
      if (!Number.isInteger(length) || length < 1) throw new RangeError("Invalid display length");
      node = document.createTextNode(el.textContent);
      el.replaceChildren(node);
    }

    /**
     * Render only changed fields. Rendering never dispatches input.
     * @param {{state?:string, lit?:number|boolean, value?:number, index?:number, text?:string|number}} patch Visual fields.
     */
    function setState(patch) {
      const {state, lit, value, index, text} = patch;
      if (state !== undefined && state !== d.gpState) d.gpState = state;
      if (lit !== undefined) {
        const brightness = unit(Number(lit));
        const flag = String(brightness > 0);
        if (d.gpLit !== flag) d.gpLit = flag;
        if (brightness !== lastBrightness) {
          el.style.setProperty("--gp-lit", brightness);
          lastBrightness = brightness;
        }
      }
      if (value !== undefined) {
        el.style.setProperty("--gp-value", unit(value));
        if (type === "gauge_radial") el.style.setProperty("--gp-angle", start + sweep * unit(value) + "deg");
      }
      if (index !== undefined && String(index) !== d.gpSelected) {
        if (!Number.isInteger(index) || index < -1 || index >= count) throw new RangeError("Invalid detent");
        d.gpSelected = index;
        for (const stop of stops) stop.dataset.gpActive = String(index >= 0 && Number(stop.dataset.gpIndex) === index);
        if (index < 0) return;
        el.style.setProperty("--gp-pos", (index + 0.5) * 100 / count + "%");
        el.style.setProperty("--gp-angle", start + sweep * index / (sweep === 360 ? count : count - 1) + "deg");
      }
      if (node && text !== undefined) {
        const next = Array.from(String(text)).slice(0, length).join("");
        if (node.data !== next) node.data = next;
      }
    }

    if (contacts.has(type)) {
      bindPointer(el, handlers, count, circular, start, sweep);
    }
    return {el, setState};
  }

  /**
   * Bind one pointer per control. Independent controls can operate concurrently.
   * @param {HTMLElement} el Hit surface.
   * @param {object} h Input callbacks.
   * @param {number} count Detent count.
   * @param {boolean} circular Use polar hit testing.
   * @param {number} start First detent in degrees.
   * @param {number} sweep Clockwise arc.
   */
  function bindPointer(el, h, count, circular, start, sweep) {
    const d = el.dataset;
    const type = d.gpType;
    const horizontal = d.gpAxis === "horizontal";
    const isSwitch = type.startsWith("switch_");
    const selector = type === "selector";
    let owner = null, x, y, last, moved, rect;

    /**
     * @param {PointerEvent} ev Pointer in viewport coordinates.
     * @returns {boolean} Outside the hit surface.
     */
    function outside(ev) {
      return ev.clientX < rect.left || ev.clientX > rect.right || ev.clientY < rect.top || ev.clientY > rect.bottom;
    }

    /**
     * @param {PointerEvent} ev Current sample.
     * @returns {string|number} Direction or detent index.
     */
    function hit(ev) {
      const u = (ev.clientX - rect.left) / rect.width;
      const v = (ev.clientY - rect.top) / rect.height;
      const axis = horizontal ? u : v;
      if (selector) {
        const stop = document.elementFromPoint(ev.clientX, ev.clientY)?.closest("[data-gp-index]");
        if (stop && el.contains(stop)) return Number(stop.dataset.gpIndex);
        if (!circular) return Math.min(count - 1, Math.floor(unit(axis) * count));
        const angle = (Math.atan2(u - .5, .5 - v) * 180 / Math.PI - start % 360 + 720) % 360;
        if (sweep === 360) return Math.round(angle * count / 360) % count;
        if (angle > sweep) return angle - sweep < 360 - angle ? count - 1 : 0;
        return Math.round(angle * (count - 1) / sweep);
      }
      if (type === "button") return "down";
      if (type === "hat_4") {
        if (Math.hypot(u - .5, v - .5) < .2) return d.gpPush === "true" ? "push" : "center";
        if (Math.abs(u - .5) > Math.abs(v - .5)) return u < .5 ? "left" : "right";
        return v < .5 ? "up" : "down";
      }
      const delta = horizontal ? ev.clientX - x : ev.clientY - y;
      if (isSwitch && Math.abs(delta) >= 8) return horizontal ? (delta < 0 ? "left" : "right") : (delta < 0 ? "up" : "down");
      if (type === "switch_3" && axis >= 1/3 && axis < 2/3) return "center";
      return horizontal ? (axis < .5 ? "left" : "right") : (axis < .5 ? "up" : "down");
    }

    /** @param {PointerEvent} ev Latest point. Emit each newly crossed position once. */
    function sample(ev) {
      const next = hit(ev);
      if (next === last) return;
      last = next;
      h.onSelect?.(next, ev);
    }

    /**
     * @param {PointerEvent} ev Final pointer sample.
     * @param {boolean} cancel Suppress tap commitment.
     */
    function end(ev, cancel) {
      if (owner !== ev.pointerId) return;
      if (!cancel && (selector || isSwitch)) {
        if (selector) sample(ev);
        else {
          moved ||= Math.abs(horizontal ? ev.clientX - x : ev.clientY - y) >= 8;
          last = hit(ev);
          h.onSelect?.(last, ev, moved);
        }
      }
      owner = null;
      delete d.gpDragging;
      if (el.hasPointerCapture(ev.pointerId)) el.releasePointerCapture(ev.pointerId);
      h.onRelease?.(last, ev, cancel);
    }

    el.addEventListener("pointerdown", ev => {
      if (owner !== null || ev.button !== 0) return;
      ev.preventDefault();
      el.setPointerCapture(ev.pointerId);
      owner = ev.pointerId;
      rect = el.getBoundingClientRect();
      x = ev.clientX;
      y = ev.clientY;
      moved = false;
      d.gpDragging = "true";
      last = hit(ev);
      h.onPress?.(last, ev);
      if (selector || type === "hat_4") h.onSelect?.(last, ev);
    });
    el.addEventListener("pointermove", ev => {
      if (owner !== ev.pointerId) return;
      if (d.gpCancelOutside === "true" && outside(ev)) return end(ev, true);
      if (isSwitch) moved ||= Math.abs(horizontal ? ev.clientX - x : ev.clientY - y) >= 8;
      if (selector || type === "hat_4" || type === "rocker") sample(ev);
    });
    el.addEventListener("pointerup", ev => end(ev, d.gpCancelOutside === "true" && outside(ev)));
    for (const name of ["pointercancel", "lostpointercapture"]) el.addEventListener(name, ev => end(ev, true));
    // Native keyboard and accessibility clicks have no corresponding pointer gesture.
    el.addEventListener("click", ev => {
      if (ev.detail || owner !== null) return;
      const stop = ev.target.closest("[data-gp-index]");
      if (selector && stop) h.onSelect?.(Number(stop.dataset.gpIndex), ev);
      if (isSwitch) h.onSelect?.(null, ev, false);
    });
  }

  // Exponential decay rate for coasting thumbwheel inertia (higher stops sooner).
  const INERTIA_FRICTION = 5.2;
  const MIN_FLICK_VEL_PX_S = 90;
  const STOP_VEL_PX_S = 18;
  const FLUSH_INTERVAL_MS = 40;

  /** Shared displacement integrator for drums and rotary dials. */
  class Wheel {
    /**
     * @param {HTMLElement} el Wheel surface with declarative calibration.
     * @param {object} opts Input callbacks.
     * @param {(payload: {count?:number, delta?:number, value?:number})=>void} [opts.onDelta] Batched movement.
     * @param {(dir:number)=>boolean} [opts.isAtSoftLimit] Block a signed direction.
     * @param {(value:number)=>void} [opts.onLocalValue] Immediate bounded position.
     * @param {()=>void} [opts.onInteractStart] Touch or mouse notch.
     * @param {()=>void} [opts.onInteractStop] End of manual and inertial movement.
     */
    constructor(el, opts) {
      this.el = el;
      const d = el.dataset;
      this.orientation = d.gpAxis || "vertical";
      this.mode = d.gpMode || "discrete";
      this.invertDrag = d.gpInvert === "true";
      this.pxPerStep = Number(d.gpStep ?? 18);
      this.stepScale = Number(d.gpScale ?? 0.1);
      this.minVal = Number(d.gpMin ?? -1);
      this.maxVal = Number(d.gpMax ?? 1);
      this.centerDetent = Number(d.gpDetent ?? 0);
      this.flushIntervalMs = Number(d.gpFlush ?? FLUSH_INTERVAL_MS);
      this.fullTravelPx = Number(d.gpTravel ?? 0);
      this.settleMs = Number(d.gpSettle ?? 300);
      this.period = Number(d.gpPeriod ?? 0);
      this.degrees = Number(d.gpDegrees ?? 1);
      if (!["discrete", "float", "bounded"].includes(this.mode) ||
          !(this.pxPerStep > 0 && this.maxVal > this.minVal && this.degrees !== 0)) {
        throw new RangeError("Invalid wheel calibration");
      }
      this.onDelta = opts.onDelta;
      this.isAtSoftLimit = opts.isAtSoftLimit || null;
      this.onLocalValue = opts.onLocalValue || null;
      this.onInteractStart = opts.onInteractStart || null;
      this.onInteractStop = opts.onInteractStop || null;

      this.visualOffsetPx = 0;
      this.accumPx = 0;
      this.pendingTicks = 0;
      this.pendingFloat = 0;
      this.boundedValue = Math.max(this.minVal, Math.min(this.maxVal, 0));
      this.unsnapped = this.boundedValue;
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
      this.settleUntil = 0;
      this.cachedSpanPx = 0;

      this._bindEvents();
      this._paintDrum();
    }

    /** @returns {boolean} True during pointer motion or coasting, excluding the settle delay. */
    isMoving() {
      return this.dragging || Boolean(this.rafId);
    }

    /**
     * Return true while the user holds, coasts, flushes, or settles this wheel.
     * During this window, browser-local input owns the visual wheel and readout.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     * @returns {boolean} True while the control is busy or settling.
     */
    isUserActive(nowMs = performance.now()) {
      return (
        this.isMoving() ||
        Boolean(this.flushTimer) ||
        nowMs < this.settleUntil
      );
    }

    /**
     * Apply visual corrections without emitting motion or interrupting a gesture.
     * @param {{value?:number, offset?:number, angle?:number}} patch Absolute bounded value, pixels or degrees.
     */
    setState(patch) {
      const {value, offset, angle} = patch;
      if (value !== undefined && this.mode === "bounded") {
        this.boundedValue = Math.max(this.minVal, Math.min(this.maxVal, value));
        this.unsnapped = this.boundedValue;
      }
      if (offset !== undefined) this.visualOffsetPx = offset;
      if (angle !== undefined) this.visualOffsetPx = angle / this.degrees;
      this._paintDrum();
    }

    /**
     * Immediately snap a bounded wheel to a local value (e.g. pressing CENTER)
     * and hold that value until telemetry finishes applying the command.
     * @param {number} val Target value in ``[minVal, maxVal]``.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     */
    setLocalBoundedValue(val, nowMs = performance.now()) {
      if (this.mode !== "bounded") return;
      this._stopInertia();
      const clamped = Math.max(this.minVal, Math.min(this.maxVal, Number(val) || 0));
      this.boundedValue = clamped;
      this.unsnapped = clamped;
      this.boundedDirty = false;
      this.settleUntil = nowMs + this.settleMs;
      if (this.onLocalValue) this.onLocalValue(this.boundedValue);
      this._paintDrum();
    }

    /**
     * Attach pointer-drag and mouse-wheel listeners to the wheel track.
     */
    _bindEvents() {
      this.el.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (this.dragging || ev.button !== 0) return;
        // Touch-to-brake: stop any coasting motion immediately without triggering pushes.
        this._stopInertia();
        this.dragging = true;
        this.activePointerId = ev.pointerId;
        this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
        this.lastPos = this._axisCoord(ev);
        this.lastMoveTime = performance.now();
        this.velocityPxS = 0;
        this.el.dataset.gpDragging = "true";
        if (this.el.setPointerCapture) {
          this.el.setPointerCapture(ev.pointerId);
        }
        if (this.onInteractStart) this.onInteractStart();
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

      /** @param {PointerEvent} ev Only an intentional lift can start coasting. */
      const endDrag = (ev) => {
        if (!this.dragging || ev.pointerId !== this.activePointerId) return;
        this.dragging = false;
        delete this.el.dataset.gpDragging;
        if (this.el.hasPointerCapture(ev.pointerId)) {
          this.el.releasePointerCapture(ev.pointerId);
        }
        this.activePointerId = null;

        const now = performance.now();
        // If finger paused >60 ms before lifting, treat as a precise stop rather than a flick.
        const idleMs = now - this.lastMoveTime;
        if (ev.type !== "pointerup" || idleMs > 60 || Math.abs(this.velocityPxS) < MIN_FLICK_VEL_PX_S) {
          this.velocityPxS = 0;
          this._flushFinal(now);
          if (this.onInteractStop) this.onInteractStop();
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
          if (this.dragging) return;
          this._stopInertia();
          if (this.onInteractStart) this.onInteractStart();
          const mag = Math.abs(ev.deltaY) >= Math.abs(ev.deltaX) ? ev.deltaY : ev.deltaX;
          if (!mag) {
            if (this.onInteractStop) this.onInteractStop();
            return;
          }
          const notchDir = mag < 0 ? -1 : 1;
          const stepPx = notchDir * this.pxPerStep;
          const now = performance.now();
          this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
          this._applyVisualDelta(stepPx, now);
          this._flushFinal(now);
          if (this.onInteractStop) this.onInteractStop();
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
      // unless invertDrag is enabled.
      let logicalPx = this.orientation === "vertical" ? -rawDeltaPx : rawDeltaPx;
      if (this.invertDrag) {
        logicalPx = -logicalPx;
      }

      if (this.isAtSoftLimit?.(Math.sign(logicalPx))) {
        this.velocityPxS = 0;
        this.accumPx = 0;
        return;
      }

      if (this.mode === "bounded") {
        // Keep sub-detent travel so slow motion can cross a sticky center.
        const spanPx = this.cachedSpanPx || 120;
        const travelPx = this.fullTravelPx || Math.max(220, spanPx * 2.0);
        const rawNext = this.unsnapped + (logicalPx / travelPx) * (this.maxVal - this.minVal);
        this.unsnapped = Math.max(this.minVal, Math.min(this.maxVal, rawNext));
        let next = this.unsnapped;
        if (this.minVal <= 0 && this.maxVal >= 0 && this.centerDetent > 0 && Math.abs(next) <= this.centerDetent) {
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
        if (this.onInteractStop) this.onInteractStop();
        return;
      }
      this.rafId = requestAnimationFrame((t) => this._stepInertia(t));
    }

    /**
     * Send one guaranteed final command when motion stops and start the telemetry settle window.
     * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
     */
    _flushFinal(nowMs = performance.now()) {
      this.settleUntil = nowMs + this.settleMs;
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
     * Report accumulated wheel motion at a steady cadence (or immediately when forced).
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
        const count = this.pendingTicks;
        this.pendingTicks = 0;
        this.onDelta?.({ count });
        this.lastFlushTime = nowMs;
      } else if (this.mode === "float") {
        if (Math.abs(this.pendingFloat) < 1e-4) return;
        const val = this.pendingFloat;
        this.pendingFloat = 0;
        this.onDelta?.({ delta: Number(val.toFixed(4)) });
        this.lastFlushTime = nowMs;
      } else if (this.mode === "bounded") {
        if (!this.boundedDirty) return;
        this.boundedDirty = false;
        this.onDelta?.({ value: Number(this.boundedValue.toFixed(4)) });
        this.lastFlushTime = nowMs;
      }
    }


    /** Publish physical movement separately from the bounded position marker. */
    _paintDrum() {
      const px = this.visualOffsetPx;
      const d = this.el.dataset;
      if (d.gpType === "continuous_dial") {
        const fraction = (this.boundedValue - this.minVal) / (this.maxVal - this.minVal);
        const angle = this.mode === "bounded"
          ? Number(d.gpStart ?? 0) + fraction * Number(d.gpSweep ?? 360)
          : px * this.degrees;
        this.el.style.setProperty("--gp-angle", angle + "deg");
      } else {
        const p = this.period;
        const offset = p ? ((px % p) + p) % p : px;
        this.el.style.setProperty("--gp-offset", offset.toFixed(2) + "px");
      }
      if (this.mode === "bounded") {
        const fraction = (this.boundedValue - this.minVal) / (this.maxVal - this.minVal);
        this.el.style.setProperty("--gp-pos", (fraction * 100).toFixed(2) + "%");
        this.el.style.setProperty("--gp-value", this.boundedValue);
      }
    }
  }

  window.GlassPad.controls = {mount};
})();
