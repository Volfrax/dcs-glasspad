import {buttonHandlers} from "/static/shared/primitives/button.js";
const canvasEl = document.querySelector("canvas");
if (!(canvasEl instanceof HTMLCanvasElement))
  throw new Error("F-16C panel canvas is missing");
const context = canvasEl.getContext("2d");
if (!context) throw new Error("F-16C panel 2D context is unavailable");
const canvas = canvasEl;
const g = context;
g.scale(2, 2);
const style = new URLSearchParams(location.search).get("style");
const clean = style === "clean",
  classic = !clean && style !== "glasspad";
const hardware = new Image();
let atlas = false;
if (classic) hardware.src = "/aircraft/f16c/static/hardware.png";
const W = classic ? "#fff1d6" : "#f3f5f0",
  M = classic ? "#d8ccb3" : "#adbdc6",
  A = classic ? "#b9e09c" : "#6bdef7",
  Y = "#ffbc67",
  G = "#b2f888",
  D = "#05090b",
  P = "#171f26",
  B = "#3a4854",
  // Match the original F-16C panel, including the Menlo fallback on iPad.
  sans = "Arial, sans-serif",
  mono = "Consolas, Menlo, monospace",
  rad = Math.PI / 180;
/** @type {F16State | null} */
let state = null;
/** @type {"" | "ICP" | "L" | "R"} */
let focusSide = "";
/** @type {F16Socket | null} */
let socket = null;
/** @type {number | undefined} */
let timeout = undefined;
/** @type {F16LastTap | null} */
let lastTap = null;
/** @type {["roll", "pitch", "master", "laser"]} */
const switchKeys = ["roll", "pitch", "master", "laser"];
/** @type {(number | null)[]} */
const pending = [null, null, null, null];
/** @type {Map<number, F16SwitchRequest>} */
const requested = new Map();
/** @type {Map<string, number>} */
const pulseTimers = new Map();
/** @type {Map<number, F16Contact>} */
const pressed = new Map();
/** @type {Map<string, number>} */
const flashes = new Map();
/** @type {F16Hit[]} */
const hit = [];
/**
 * @param {number | null | undefined} n
 * @returns {string}
 */
const pretty = (n) =>
  typeof n === "number" && Number.isFinite(n) ? n.toLocaleString("en-US") : "—";
/**
 * @param {number} x
 * @param {number} y
 * @param {number} z
 * @param {() => void} fn
 */
function local(x, y, z, fn) {
  g.save();
  g.translate(x, y);
  g.scale(z, z);
  fn();
  g.restore();
}
/**
 * @param {string | HTMLCanvasElement | null} c
 * @param {string | null} [e]
 * @param {number} [w]
 * @param {[number, number, number, number]} [textureBox]
 */
function finish(c, e, w = 1, textureBox) {
  if (c instanceof HTMLCanvasElement) {
    if (!textureBox) throw new Error("Canvas fill requires a texture box");
    g.save();
    g.clip();
    // Crop a small patch per part, avoiding large repeating pattern shaders.
    const [x, y, w, h] = textureBox;
    const sx = Math.abs(Math.round(x * 2)) % Math.max(1, c.width - w * 2);
    const sy = Math.abs(Math.round(y * 2)) % Math.max(1, c.height - h * 2);
    g.drawImage(
      c,
      sx,
      sy,
      Math.min(c.width, w * 2),
      Math.min(c.height, h * 2),
      x,
      y,
      w,
      h,
    );
    g.restore();
  } else if (c) {
    g.fillStyle = c;
    g.fill();
  }
  if (e) {
    g.strokeStyle = e;
    g.lineWidth = w;
    g.stroke();
  }
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {string | HTMLCanvasElement | null} c
 * @param {number} [r]
 * @param {string | null} [e]
 * @param {number} [b]
 */
function rect(x, y, w, h, c, r = 0, e = null, b = 1) {
  g.beginPath();
  g.roundRect(x, y, w, h, r);
  finish(c, e, b, [x, y, w, h]);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} r
 * @param {string | HTMLCanvasElement | null} [c]
 * @param {string | null} [e]
 * @param {number} [w]
 */
function circ(x, y, r, c = null, e = null, w = 1) {
  g.beginPath();
  g.arc(x, y, r, 0, 2 * Math.PI);
  finish(c, e, w, [x - r, y - r, r * 2, r * 2]);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} a
 * @param {number} b
 * @param {string} [c]
 * @param {number} [w]
 */
function line(x, y, a, b, c = M, w = 1) {
  g.beginPath();
  g.moveTo(x, y);
  g.lineTo(a, b);
  finish(null, c, w);
}
/**
 * @param {[number, number][]} points
 * @param {string | HTMLCanvasElement | null} c
 * @param {string | null} [e]
 * @param {number} [w]
 */
function path(points, c, e, w = 1) {
  g.beginPath();
  points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  if (c) g.closePath();
  finish(c, e, w);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {string} s
 * @param {number} [f]
 * @param {string} [c]
 * @param {number} [max]
 * @param {string} [font]
 * @param {number} [b]
 * @param {CanvasTextAlign} [align]
 */
function txt(
  x,
  y,
  s,
  f = 15,
  c = W,
  max = 1200,
  font = sans,
  b = 600,
  align = "center",
) {
  g.font = b + " " + f + "px " + font;
  g.textAlign = align;
  g.textBaseline = "middle";
  g.fillStyle = c;
  g.fillText(s, x, y + 0.6, max);
}
// Same shared photographs and multiply blend as the upstream keycaps.
// Pre-bake once, not once per key per frame. Solid paint while loading.
/** @type {F16Paint} */
const paint = { panel: "#303845", key: "#596471", round: "#3a444e" };
/**
 * @param {string} source
 * @param {number} size
 * @param {Record<string, string>} tints
 */
async function coat(source, size, tints) {
  const img = new Image();
  img.src = "/static/textures/" + source + ".jpg?v=3";
  await img.decode();
  for (const [part, tint] of Object.entries(tints)) {
    if (part !== "panel" && part !== "key" && part !== "round") continue;
    const swatch = document.createElement("canvas");
    swatch.width = swatch.height = size * 2;
    const ctx = swatch.getContext("2d");
    if (!ctx) throw new Error("2D canvas context is unavailable");
    ctx.fillStyle = tint;
    ctx.fillRect(0, 0, size * 2, size * 2);
    ctx.globalCompositeOperation = "multiply";
    ctx.drawImage(img, 0, 0, size * 2, size * 2);
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = classic
      ? { panel: "#3d383431", key: "#918b8295", round: "#514e4b76" }[part]
      : { panel: "#4c566044", key: "#89929b8a", round: "#65717e70" }[part];
    ctx.fillRect(0, 0, size * 2, size * 2);
    paint[part] = swatch;
  }
  draw();
}
const coats = clean
  ? Promise.resolve()
  : Promise.all([
      classic
        ? hardware.decode().then(() => {
            atlas = true;
            draw();
          })
        : null,
      coat("panel_metal_weathered", 480, {
        panel: classic ? "#888279" : "#687887",
      }),
      coat("key_powder_coat", 320, { key: "#b7d8df", round: "#91a8b4" }),
    ]).catch(() => draw());
// Use unlabelled hardware from the supplied reference, never its displayed values.
/**
 * @param {number} sx
 * @param {number} sy
 * @param {number} sw
 * @param {number} sh
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 */
function detail(sx, sy, sw, sh, x, y, w, h) {
  g.drawImage(hardware, sx, sy, sw, sh, x, y, w, h);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} [r]
 */
function screw(x, y, r = 7) {
  if (atlas) {
    g.save();
    g.beginPath();
    g.arc(x, y, r + 2, 0, Math.PI * 2);
    g.clip();
    detail(420, 428, 28, 28, x - r - 2, y - r - 2, r * 2 + 4, r * 2 + 4);
    g.restore();
    return;
  }
  if (clean) return;
  circ(x, y + 1, r + 2, "#101112", "#515251", 0.75);
  circ(x, y, r, "#484b4e", "#080808");
  local(x, y, 1, () => {
    g.rotate((x + y) * 0.08);
    for (let i = 0; i < 2; i++) {
      line(-r * 0.61, 1, r * 0.61, 1, "#626260", 1.8);
      line(-r * 0.61, 0, r * 0.61, 0, "#111214", 1.8);
      g.rotate(Math.PI / 2);
    }
  });
}
/**
 * @param {number} w
 * @param {number} h
 */
function face(w, h) {
  rect(1, 1, w - 2, h - 2, paint.panel, 10, "#161a20", 1.5);
  if (atlas) {
    g.save();
    g.beginPath();
    g.roundRect(0, 0, w, h, 11);
    g.clip();
    // Use a continuous edge sample on all four sides.
    g.globalAlpha = 0.62;
    for (const len of [w, h, w, h]) {
      detail(461, 413, 337, 11, 0, 0, len, 7);
      g.translate(len, 0);
      g.rotate(Math.PI / 2);
    }
    g.restore();
  }
  rect(2, 2, w - 4, h - 4, null, 9, classic ? "#655e53" : "#677381", 0.85);
}
/**
 * @param {string} id
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {string} [label]
 * @param {F16KeyOptions} [opt]
 */
function key(id, x, y, w, h, label = "", opt = {}) {
  const {
    on = false,
    circle = false,
    font = 16,
    r = 6,
    px = 2,
    py = 2,
    grip = false,
  } = opt;
  const push = down(id),
    cx = x + w / 2,
    cy = y + h / 2;
  zone(id, x - px, y - py, w + 2 * px, h + 2 * py);
  /**
   * @param {number} inset
   * @param {number} dy
   * @param {string | HTMLCanvasElement | null} fill
   * @param {string | null} edge
   * @param {number} [b]
   */
  function cap(inset, dy, fill, edge, b = 1) {
    if (circle) circ(cx, cy + dy, w / 2 - inset, fill, edge, b);
    else
      rect(
        x + inset,
        y + dy + inset,
        w - inset * 2,
        h - inset * 2,
        fill,
        Math.max(1, r - inset * 0.35),
        edge,
        b,
      );
  }
  if (atlas && grip && !push) {
    const size = Math.min(w, h) + 1;
    detail(99, 191, 43, 46, cx - size / 2, cy - size / 2, size, size);
    return;
  }
  const d = push ? 2 : 0;
  cap(-0.7, 1, "#11151a", "#0b0d11", 1.15);
  cap(0.6, 1, "#20252d", "#12151b");
  cap(1, d, "#828e96", "#151a20");
  cap(
    2,
    d,
    push
      ? "#252e38"
      : on
        ? classic
          ? "#2c402e"
          : "#163f46"
        : circle
          ? paint.round
          : paint.key,
    push ? W : on ? A : "#697783",
    0.7,
  );
  if (!circle && !push) {
    line(x + 5, y + 2, x + w - 5, y + 2, "#a5b0b8", 0.9);
    line(x + 3, y + h - 2, x + w - 3, y + h - 2, "#252c34", 1.8);
  }
  if (grip) {
    if (clean) line(cx - 8, cy, cx + 8, cy, W, 2.8);
    else cap(6, d, null, push ? W : "#ced1cc", 1);
  }
  if (on) line(cx - 19, y + 6, cx + 19, y + 6, A, 2.5);
  if (atlas && circle && !push) {
    // Preserve the outer rings, redraw all legends at native canvas resolution.
    g.save();
    g.beginPath();
    g.arc(cx, cy, w / 2, 0, Math.PI * 2);
    g.arc(cx, cy, w * 0.401, 0, Math.PI * 2, true);
    g.clip("evenodd");
    detail(580, 29, 58, 58, x, y, w, h);
    g.restore();
  }
  if (atlas && !circle && !push && !on && !grip) {
    // Use the photographed unmarked rim of the 3 key. Live legends stay vector.
    const t = 4;
    detail(602, 94, 64, 9, x - 1, y - 1, w + 2, t + 1);
    detail(602, 155, 64, 7, x - 1, y + h - t, w + 2, t + 1);
    detail(602, 102, 8, 53, x - 1, y + t, t + 1, h - 2 * t);
    detail(658, 102, 8, 53, x + w - t, y + t, t + 1, h - 2 * t);
  }
  if (label) txt(cx, cy + (push ? 1 : 0), label, font, on ? A : W, w - 9);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} amount
 * @param {string} col
 */
function toggle(x, y, amount, col) {
  const ty = y + amount;
  if (atlas) {
    g.save();
    g.translate(x, y);
    if (amount < 0) g.scale(1, -1);
    g.beginPath();
    g.arc(0, 0, 20, 0, Math.PI * 2);
    g.clip();
    detail(50, 108, 40, 20, -20, -20, 40, 20);
    g.scale(1, -1);
    detail(50, 108, 40, 20, -20, -20, 40, 20);
    g.restore();
    if (amount) {
      g.save();
      g.translate(x, y);
      if (amount < 0) g.scale(1, -1);
      g.beginPath();
      g.roundRect(-9, -4, 18, Math.abs(amount) + 12, 9);
      g.clip();
      detail(61, 124, 17, 39, -9, -4, 18, Math.abs(amount) + 12);
      g.restore();
    } else {
      g.save();
      g.beginPath();
      g.arc(x, y, 10, 0, 2 * Math.PI);
      g.clip();
      detail(237, 108, 20, 20, x - 10, y - 10, 20, 20);
      g.restore();
    }
    return;
  }
  circ(x, y + 2, 21, "#0e0e0e", "#555655");
  circ(x, y, 18.7, "#9b9b95", "#151616", 1.3);
  circ(x, y, 16, "#484c4e", "#242425");
  circ(x, y, 13, "#141315", "#423d39", 1.4);
  circ(x, y, 10, "#505357");
  if (amount) {
    line(x + 2, y, x + 2, ty + 2, "#09090a", 14);
    line(x, y, x, ty, "#888780", 11);
    line(x - 2, y, x - 2, ty, "#d5d1c7", 3.5);
  }
  circ(x, ty + 1, 10.5, "#151515");
  circ(x, ty, 9.5, "#a6a9a8", col, 1.25);
  circ(x, ty, 6.5, "#71777a", "#53595a", 0.8);
}

/**
 * @param {string} id
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {F16ZoneOptions} [opt]
 */
function zone(id, x, y, w, h, opt = {}) {
  const m = g.getTransform();
  hit.push({
    id,
    x: (m.a * x + m.e) / 2,
    y: (m.d * y + m.f) / 2,
    w: (w * m.a) / 2,
    h: (h * m.d) / 2,
    ...opt,
  });
}
/** @param {string} id */
function down(id) {
  return (
    flashes.has(id) || Array.from(pressed.values()).some((p) => p.id === id)
  );
}
/**
 * @param {number} x
 * @param {number} y
 * @param {boolean} up
 * @param {string} [c]
 * @param {number} [r]
 */
function tri(x, y, up, c = W, r = 7) {
  let d = up ? 1 : -1;
  path(
    [
      [x, y - d * r * 0.76],
      [x + r, y + d * r * 0.76],
      [x - r, y + d * r * 0.76],
    ],
    c,
  );
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} amount
 * @param {string} col
 */
function handle(x, y, amount, col) {
  if (!clean) return toggle(x, y, amount * 0.84, col);
  const ty = y + amount;
  rect(x - 13, y - 51, 26, 102, "#10161b", 13, "#47545f");
  rect(x - 6, y - 45, 12, 90, "#04080b", 6, "#242e34");
  circ(x, y, 20, "#1b232c", "#51606b", 1.2);
  circ(x, y, 16, "#060a0d", "#080c10", 1.5);
  circ(x, y, 12, "#343f49", "#77848d");
  if (amount) {
    line(x, y, x, ty, "#06090d", 18);
    line(x, y, x, ty, "#657684", 12);
    line(x - 3, y, x - 3, ty, "#a9b9c1", 3);
  }
  rect(x - 17, ty - 12, 34, 27, "#050708", 6, "#080b0e");
  rect(x - 17, ty - 13, 34, 25, "#83929b", 5, "#c5d1d9");
  for (const a of [-6, 6]) line(x - 10, ty + a, x + 10, ty + a, "#475764", 1.7);
  rect(x - 15, ty - 2.6, 30, 5.2, "#203643", 1);
  rect(x - 14, ty - 1.5, 28, 3, col, 1);
}
/**
 * @param {number} x
 * @param {number} start
 */
function pair(x, start) {
  local(x, 6, 1, () => {
    face(400, 156);
    if (atlas)
      for (const sx of [14, 386]) for (const sy of [14, 142]) screw(sx, sy, 6);
    line(200, 13, 200, 143, "#41505e");
    for (let k = 0; k < 2; k++)
      local(k * 200, 0, 1, () => {
        const n = start + k,
          list = [
            ["HDG SEL", "ATT HOLD", "STRG SEL"],
            ["ALT HOLD", "A/P OFF", "ATT HOLD"],
            ["ARM", "OFF", "SIM"],
            ["ARM", "OFF"],
          ][n],
          title = ["ROLL", "PITCH", "MASTER ARM", "LASER ARM"][n],
          raw = state?.args?.[switchKeys[n]],
          request = requested.get(n),
          pos =
            pending[n] ??
            (request && !request.failed
              ? request.index
              : typeof raw === "number" && Number.isFinite(raw)
                ? 1 - Math.round(raw)
                : null),
          color = n >= 2 && pos === 0 ? Y : A;
        const inset = n > 1 ? 65 : 42;
        line(15, 19, 100 - inset, 19, "#52616e");
        line(100 + inset, 19, 185, 19, "#52616e");
        txt(100, 19, title, 15, M);
        const d = list.length === 3 ? 39 : 56;
        list.forEach((s, i) => {
          const y = 92 + (i - (list.length - 1) / 2) * d,
            on = i === pos;
          zone("S" + n + i, 2, y - d / 2, 196, d, { sw: n, idx: i });
          if (on)
            rect(
              70,
              y - 16,
              117,
              32,
              pending[n] != null
                ? "#495a68"
                : color === Y
                  ? "#4a3521"
                  : classic
                    ? "#273929"
                    : "#163541",
              5,
              on && color === Y ? "#a3743f" : classic ? "#58624a" : "#285565",
            );
          line(55, y, 65, y, on ? color : "#60707d", on ? 2.4 : 1.2);
          txt(128, y, s, on ? 17 : 16, on ? color : "#d2dce2", 111);
        });
        const known =
          pos !== null && Number.isInteger(pos) && pos >= 0 && pos < list.length;
        const offset = known ? (pos - (list.length - 1) / 2) * d : 0;
        // Keep the hardware visible before telemetry arrives, without claiming a detent.
        g.save();
        if (!known) g.globalAlpha = 0.55;
        handle(34, 92, offset, known ? color : M);
        if (!clean && offset === 0) {
          circ(34, 92, 11, "#17191b", "#cecec6", 1);
          circ(34, 92, 9, "#939692", "#35383b", 1);
          circ(34, 92, 6.8, "#505454", "#c3c5be", 0.9);
          line(29, 92, 39, 92, known ? color : "#ddd", 2.5);
        }
        g.restore();
        if (!known) txt(34, 131, "—", 14, M);

        if (request) txt(178, 19, request.failed ? "!" : "…", 18, Y);
      });
  });
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 */
function ded(x, y, w, h) {
  local(x, y, 1, () => {
    if (atlas) face(w, h);
    else rect(0.5, 0.5, w - 1, h - 1, "#080e0b", 10, "#45524f");
    rect(5, 5, w - 10, h - 10, "#08100b", 7, "#122019");
    const cw = (w - 21) / 25,
      ch = (h - 16) / 5;
    /**
     * @param {number} i
     * @param {number} j
     * @param {string} text
     * @param {boolean} [inv]
     */
    const cell = (i, j, text, inv = false) => {
      Array.from(text).forEach((v, k) => {
        if (i + k >= 25 || j >= 5) return;
        const cx = 10.5 + (i + k + 0.5) * cw,
          cy = 8 + (j + 0.5) * ch,
          ink = inv ? "#0b160e" : G;
        if (inv)
          rect(cx - cw / 2, cy - ch * 0.44, cw + 0.25, ch * 0.88, G, 0.7);
        if (v === "↕") {
          tri(cx, cy - 5, true, ink, 5.5);
          tri(cx, cy + 5, false, ink, 5.5);
        } else if (v === "°") circ(cx, cy - 6, 3.75, null, ink, 2.1);
        else txt(cx, cy, v, Math.min(ch * 0.91, cw * 1.7), ink, cw, mono, 700);
      });
    };
    g.shadowBlur = 5;
    g.shadowColor = "#97f97338";
    const grid = state?.grid || [];
    for (const row of grid) cell(...row);
    if (Object.keys(state?.ded || {}).length > grid.length)
      txt(w - 6, 10, "!", 13, Y);
  });
}
/** @type {Partial<Record<F16PadDir, [number, number]>>} */
const arrows = { UP: [0, -1], DOWN: [0, 1], RTN: [-1, 0], SEQ: [1, 0] };
/** @type {F16PadDir} */
let glow = "";
/** @type {number | undefined} */
let timer;
/**
 * @param {number} x
 * @param {number} y
 * @param {number} dx
 * @param {number} dy
 * @param {number} r
 * @param {string} c
 */
function arrowhead(x, y, dx, dy, r, c) {
  path(
    [
      [x + dx * r * 0.85, y + dy * r * 0.85],
      [x - dx * r * 0.72 + dy * r, y - dy * r * 0.72 - dx * r],
      [x - dx * r * 0.72 - dy * r, y - dy * r * 0.72 + dx * r],
    ],
    c,
  );
}
/**
 * @param {F16PadDir | undefined} a
 */
function rocker(a) {
  const [dx, dy] = (a && arrows[a]) || [0, 0];
  for (const sign of [-1, 1]) {
    const name = sign < 0 ? "RTN" : "SEQ";
    txt(sign * 43, 0, name, 18, a === name ? A : W, 29);
    arrowhead(
      0,
      sign * 43,
      0,
      sign,
      8,
      a === (sign < 0 ? "UP" : "DOWN") ? A : W,
    );
  }
  circ(0, 1, 25, "#101112", "#555653", 1.3);
  circ(0, 0, 21, "#42474a", "#0a0a0b", 1.25);
  circ(0, 0, 16, "#131517", "#555550");
  line(0, 0, dx * 22, dy * 22, "#aaa89f", 10);
  const x = dx * 18,
    y = dy * 18;
  if (atlas) {
    g.save();
    g.beginPath();
    g.arc(0, 0, 25, 0, Math.PI * 2);
    g.clip();
    detail(578, 318, 55, 54, -25, -25, 50, 50);
    g.restore();
    g.save();
    g.beginPath();
    g.roundRect(x - 12, y - 13, 24, 26, 5);
    g.clip();
    detail(592, 343, 26, 26, x - 12, y - 13, 24, 26);
    g.restore();
    if (a) rect(x - 12, y - 13, 24, 26, null, 5, A, 1.5);
    return;
  }
  rect(x - 10, y - 14, 20, 30, "#babcb9", 3, a ? A : "#181919", 1.5);
  for (let i = -2; i <= 2; i++)
    line(x - 8, y + 4 * i, x + 8, y + 4 * i, "#55585c", 1.5);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} [scale]
 */
function pad(x, y, scale = 1) {
  local(x, y, scale, () => {
    const gesture = Array.from(pressed.values()).find((t) => t.pad);
    rocker(gesture ? gesture.dir : glow);
    zone("dobber", -60, -60, 120, 120, { pad: true });
  });
}

/** @param {F16Contact} a */
function startPad(a) {
  const scale = a.w / 120,
    x = (a.p[0] - a.x) / scale - 60,
    y = (a.p[1] - a.y) / scale - 60;
  a.cx = x;
  a.cy = y;
  a.dir = "";
  a.relative = Math.abs(x) <= 20 && Math.abs(y) <= 20;
  a.lock = "";
  updatePad(a, a.p);
}
/**
 * @param {number} x
 * @param {number} y
 * @returns {F16PadDir}
 */
function cardinal(x, y) {
  if (Math.max(Math.abs(x), Math.abs(y)) < 13) return "";
  if (Math.abs(x) > Math.abs(y) * 1.18) return x < 0 ? "RTN" : "SEQ";
  if (Math.abs(y) > Math.abs(x) * 1.18) return y < 0 ? "UP" : "DOWN";
  return "";
}
/**
 * @param {F16Contact} a
 * @param {[number, number]} p
 */
function updatePad(a, p) {
  const scale = a.w / 120,
    x = (p[0] - a.x) / scale - 60,
    y = (p[1] - a.y) / scale - 60;
  const u = x - (a.cx ?? 0),
    v = y - (a.cy ?? 0);
  if (a.relative) {
    const d = cardinal(u, v);
    if (!a.lock && d) a.lock = d;
    const lock = a.lock ?? "";
    const vec = arrows[lock];
    a.dir = vec && u * vec[0] + v * vec[1] > 9 ? lock : "";
  } else if (
    Math.abs(x) > 60 ||
    Math.abs(y) > 60 ||
    (Math.abs(x) <= 20 && Math.abs(y) <= 20)
  ) {
    a.dir = "";
  } else {
    const edge = Math.abs(y);
    a.dir =
      Math.abs(x) > edge ? (x < 0 ? "RTN" : "SEQ") : y < 0 ? "UP" : "DOWN";
  }
}
/**
 * @param {F16Contact} a
 * @param {[number, number]} p
 * @param {boolean} cancel
 */
function finishPad(a, p, cancel) {
  if (cancel || !state) return;
  updatePad(a, p);
  if (!a.dir) return;
  glow = a.dir;
  clearTimeout(timer);
  timer = setTimeout(() => {
    glow = "";
    draw();
  }, 145);
  pulse(a.dir);
}
// Positions in the enlarged view follow the 432 x 314 ICP in ED's guide, p. 99.
/** @param {boolean} full */
function keyboard(full) {
  ["COM1", "COM2", "IFF", "LIST", "A-A", "A-G"].forEach((s, i) => {
    const size = full ? 45 : 51,
      cx = full ? 58 + i * 63 : 36 + i * 60,
      cy = full ? 32 : 35;
    key(
      s.replace("-", ""),
      cx - size / 2,
      cy - size / 2,
      size,
      size,
      i < 2 ? "" : s,
      { circle: true, font: 15, px: 4, py: 4 },
    );
    if (i < 2) {
      txt(cx, cy - 7, "COM", full ? 12 : 13);
      txt(cx, cy + 8, s[3], full ? 15 : 16);
    }
  });
  const names = [
    "T-ILS",
    "ALOW",
    "",
    "RCL",
    "STPT",
    "CRUS",
    "TIME",
    "ENTR",
    "MARK",
    "FIX",
    "A-CAL",
    "M-SEL",
  ];
  names.forEach((s, i) => {
    const col = i % 4,
      row = Math.floor(i / 4);
    const code = "123R456E7890"[i],
      act = code === "R" || code === "E";
    const cx = full
      ? [78, 137, 196, act ? 273 : 254][col]
      : [51, 134, 217, act ? 321 : 300][col];
    const cy = full ? 95 + 59 * row : 102 + 62 * row;
    const w = full ? 47 : 65,
      h = full ? 47 : 54;
    key(act ? s : "digit" + code, cx - w / 2, cy - h / 2, w, h, act ? s : "", {
      font: full ? 15 : 16,
      px: full ? 5 : 6,
      py: full ? 5 : 3.8,
    });
    if (!act) {
      const dir = { 2: "N", 4: "W", 6: "E", 8: "S", 0: "–" }[code];
      if (s) txt(cx, cy - (full ? 9 : 14), s, 13, W, w - 10);
      txt(cx, cy + (full ? 9 : 9.5), code, full ? 19 : 28);
      if (dir) txt(cx + w / 2 - 10, cy + (full ? 10 : 16), dir, 10);
    }
  });
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 * @param {string} up
 * @param {string} dn
 */
function stepper(x, y, w, h, up, dn) {
  rect(x - 2, y - 2, w + 4, h + 4, "#0b0c0e", 5, "#62615e");
  for (let i = 0; i < 2; i++) {
    const id = i ? dn : up,
      top = y + (i * h) / 2;
    zone(id, x - 5, top, w + 10, h / 2);
    rect(x, top, w, h / 2, down(id) ? "#272a2d" : paint.key, 3, "#161719");
    tri(x + w / 2, top + h / 4, !i, down(id) ? A : W, w * 0.19);
  }
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} size
 * @param {boolean} close
 */
function expandKey(x, y, size, close) {
  key("expand", x, y, size, size);
  const gap = size * 0.23,
    arm = size * 0.16;
  for (const i of [-1, 1])
    for (const j of [-1, 1]) {
      const a = x + size / 2 + gap * i,
        b = y + size / 2 + gap * j;
      const u = a - arm * i,
        v = b - arm * j;
      path(
        close
          ? [
              [u, b],
              [u, v],
              [a, v],
            ]
          : [
              [u, b],
              [a, b],
              [a, v],
            ],
        null,
        W,
        size * 0.045,
      );
    }
}
function icp() {
  local(414, 170, 1, () => {
    face(372, 400);
    keyboard(false);
    line(14, 66, 358, 66, B);
    line(14, 265, 358, 265, B);
    txt(33, 332, "DED", 13);
    stepper(56, 281, 48, 102, "dedUp", "dedDown");
    pad(186, 332);
    expandKey(281, 303, 58, false);
    screw(16, 383, 6);
    screw(356, 383, 6);
  });
}
// Bounded vertical ThumbWheel from the C-130J ap_panel.js, adapted to this
// canvas and the UFC's absolute 0..1 commands. No dependency on another plugin.
/** @type {Map<string, ThumbWheel>} */
const wheels = new Map();
const travel = 220,
  flushMs = 40,
  settleMs = 300;
/**
 * @param {number} v
 * @returns {number}
 */
const bounded = (v) => Math.max(0, Math.min(1, v));

export class ThumbWheel {
  /**
   * @param {F16WheelId} id
   * @param {number} x
   * @param {number} y
   * @param {DOMMatrix} matrix
   */
  constructor(id, x, y, matrix) {
    this.id = id;
    this.x = x;
    this.y = y;
    this.matrix = matrix;
    this.value = this.velocity = this.frame = this.timer = this.holdUntil = 0;
    this.lastSend = -Infinity;
    this.dragging = false;
    this.dirty = false;
    this.moved = false;
    this.brake = false;
    this.lastY = 0;
    this.lastTime = 0;
  }

  /** @param {number} now */
  sync(now) {
    if (!this.dragging && !this.frame && now >= this.holdUntil)
      this.value = bounded(state?.args?.[this.id] ?? 0);
  }

  // Paint just the moving drum during a flick. Static keys and DED stay put.
  paint() {
    const { x, y, value } = this;
    const active = this.dragging || this.frame;
    g.save();
    g.setTransform(this.matrix);
    rect(x - 2, y - 2, 33, 106, "#0c0f14", 5, active ? "#77aa82" : "#4b535c");
    g.beginPath();
    g.roundRect(x, y, 29, 102, 4);
    g.clip();
    // Ten design pixels per ridge. Discrete bands instead of CSS gradients.
    const pitch = (10 * 432) / 822;
    const offset = ((1 - value) * travel * 432) / 822;
    for (let top = y - pitch + (offset % pitch); top < y + 102; top += pitch) {
      const edge = Math.min(top - y, y + 102 - top);
      const color = edge < 6 ? "#343d49" : edge < 16 ? "#56616d" : "#7c8996";
      rect(x, top, 29, pitch + 0.5, "#1b212b");
      rect(x, top + pitch * 0.18, 29, pitch * 0.53, color);
      line(
        x,
        top + pitch * 0.31,
        x + 29,
        top + pitch * 0.31,
        edge < 12 ? "#68747f" : "#a5b1ba",
        0.65,
      );
    }
    for (const side of [x + 0.7, x + 28.3])
      line(side, y, side, y + 102, "#10141aba", 1.6);
    if (active) rect(x, y + 99 - value * 99, 29, 3, A);
    g.restore();
  }

  /** @param {boolean} [force] */
  flush(force = false) {
    if (force) {
      clearTimeout(this.timer);
      this.timer = 0;
      this.holdUntil = performance.now() + settleMs;
    }
    if (!this.dirty || !state || !socket?.isOpen()) return;
    const now = performance.now(),
      wait = this.lastSend + flushMs - now;
    if (!force && wait > 0) {
      if (!this.timer)
        this.timer = setTimeout(() => {
          this.timer = 0;
          this.flush();
        }, Math.ceil(wait));
      return;
    }
    this.lastSend = now;
    this.dirty = false;
    socket.send({
      type: "axis",
      key: this.id,
      value: Number(this.value.toFixed(4)),
    });
  }

  /** @param {boolean} [cancel] */
  stop(cancel = false) {
    cancelAnimationFrame(this.frame);
    clearTimeout(this.timer);
    this.velocity = this.frame = this.timer = 0;
    this.dragging = false;
    if (cancel) {
      this.dirty = false;
      this.holdUntil = 0;
    } else this.flush(true);
  }

  /** @param {number} dy */
  turn(dy) {
    const next = bounded(this.value - dy / travel);
    if (next !== this.value) {
      this.value = next;
      this.dirty = !!state && !!socket?.isOpen();
      this.flush();
    }
    if (next === 0 || next === 1) this.velocity = 0;
    this.paint();
  }

  /** @param {number} direction */
  step(direction) {
    this.turn(direction * travel * 0.05);
    this.flush(true);
  }

  /** @param {number} y */
  start(y) {
    this.sync(performance.now());
    this.brake = !!this.frame;
    if (this.frame) this.stop();
    this.dragging = true;
    this.moved = false;
    this.lastY = y;
    this.lastTime = performance.now();
    this.velocity = 0;
  }

  /** @param {number} y */
  move(y) {
    const dy = y - this.lastY;
    if (!dy || (!this.moved && Math.abs(dy) < 4)) return;
    const now = performance.now(),
      elapsed = now - this.lastTime;
    // Smooth velocity, including sparse reports and a final pointerup sample.
    this.velocity =
      (elapsed > 60 ? 0 : this.velocity * 0.65) +
      (0.35 * dy * 1000) / Math.max(8, elapsed);
    this.lastTime = now;
    this.lastY = y;
    this.moved = true;
    this.turn(dy);
  }

  /**
   * @param {number} y
   * @param {number} mid
   * @param {boolean} cancel
   */
  end(y, mid, cancel) {
    if (cancel) return this.stop(true);
    this.move(y);
    if (!this.moved && !this.brake) this.step(y < mid ? -1 : 1);
    this.dragging = false;
    const now = performance.now();
    if (now - this.lastTime > 60 || Math.abs(this.velocity) < 90)
      return this.stop();
    this.lastTime = now;
    this.frame = requestAnimationFrame((t) => this.coast(t));
  }

  /** @param {number} now */
  coast(now) {
    const dt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
    this.lastTime = now;
    this.turn(this.velocity * dt);
    this.velocity *= Math.exp(-5.2 * dt);
    if (Math.abs(this.velocity) < 18) {
      this.stop();
      this.paint();
    } else this.frame = requestAnimationFrame((t) => this.coast(t));
  }
}

/**
 * @param {F16WheelId} id
 * @param {number} x
 * @param {number} y
 */
function wheel(id, x, y) {
  const matrix = g.getTransform();
  let drum = wheels.get(id);
  if (!drum) {
    drum = new ThumbWheel(id, x, y, matrix);
    wheels.set(id, drum);
  }
  drum.matrix = matrix;
  drum.sync(performance.now());
  zone(id, x - 5, y - 4, 40, 111, { wheel: drum });
  drum.paint();
}
function resetWheels() {
  for (const w of wheels.values()) w.stop(true);
  wheels.clear();
}
function fullICP() {
  ded(6, 6, 822, 216);
  local(6, 230, 822 / 432, () => {
    face(432, 314);
    for (const x of [17, 415]) for (const y of [17, 297]) screw(x, y, 9);
    keyboard(true);
    line(328, 67, 328, 289, W, 1.1);
    line(328, 289, 375, 289, W, 1.1);
    wheel("sym", 4, 43);
    wheel("brt", 4, 181);
    wheel("depr", 399, 43);
    wheel("cont", 399, 181);
    /**
     * @param {string} s
     * @param {number} x
     * @param {number} y
     * @param {number} [step]
     */
    function vertical(s, x, y, step = 12) {
      [...s].forEach((c, i) => txt(x, y + i * step, c, 13));
    }
    vertical("SYM", 42, 79);
    vertical("BRT", 42, 204);
    vertical("DEPR", 389, 71);
    vertical("CONT", 389, 190);
    vertical("RET", 378, 76);
    vertical("FLIR", 335, 148);
    txt(43, 159, "OFF", 11);
    txt(45, 276, "OFF", 11);
    key("WX", 338, 85, 37, 37, "WX", { circle: true, font: 14, px: 4, py: 4 });
    stepper(345, 144, 28, 60, "flirUp", "flirDown");
    stepper(65, 248, 32, 56, "dedUp", "dedDown");
    pad(169, 273, 0.64);
    auxSwitch(
      254,
      273,
      "drift",
      ["DRIFT C/O", "NORM", "WARN RESET"],
      ["driftOn", "driftOff", "warn"],
    );
    auxSwitch(
      352,
      251,
      "gain",
      ["GAIN", "LVL", "AUTO"],
      ["gainUp", "gainMid", "gainDown"],
    );
  });
  local(836, 6, 1, () => {
    face(358, 94);
    txt(112, 47, "ICP  /  DED", 31);
    expandKey(277, 16, 62, true);
  });
  rwr(836, 108, 358, 386);
  fuel(836, 502, 358, 326);
}
/**
 * @param {number} x
 * @param {number} y
 * @param {"drift" | "gain"} arg
 * @param {string[]} labels
 * @param {string[]} ids
 */
function auxSwitch(x, y, arg, labels, ids) {
  const shift = 25;
  const pos = state?.args?.[arg] ?? 0;
  labels.forEach((s, i) => {
    const cx = x + (i === 1 ? (arg === "gain" ? 27 : 38) : 0),
      cy = y + (i - 1) * shift;
    const w = i === 1 ? 25 : arg === "gain" ? 43 : 68;
    zone(ids[i], cx - w / 2, cy - 10.5, w, 21);
    txt(cx, cy, s, 12, down(ids[i]) ? A : W, w);
  });
  zone(arg + "Lever", x - 14, y - 14, 28, 28, { lever: ids });
  const drag = Array.from(pressed.values()).find((t) => t.id === arg + "Lever");
  local(x, y, 0.75, () => toggle(0, 0, -(drag?.value ?? pos) * 15, "#b7b4aa"));
}

/**
 * @param {number} i
 * @returns {number}
 */
function screenEdge(i) {
  return 50 + i * 52;
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} idx
 */
function mfd(x, y, w, idx) {
  const side = idx ? "R" : "L";
  local(x, y, w / 400, () => {
    face(400, 400);
    for (const x of [24, 376])
      for (const y of [24, 376])
        if (!focusSide || x !== 24 || y !== 24) screw(x, y, 10);
    rect(44, 44, 312, 312, "#030609", 3, "#48545e", 1);
    local(46, 46, 1, () => {
      g.beginPath();
      g.rect(0, 0, 308, 308);
      g.clip();
      zone("z" + idx, 0, 0, 308, 308, { screen: idx });
      instrument(idx, 0, 0, 308, 1);
    });
    for (let i = 0; i < 5; i++) {
      const p = 46 + screenEdge(i);
      key(side + (i + 1), p - 22, 5, 44, 36, "", {
        r: 5,
        grip: true,
        px: 3.8,
        py: 4,
      });
      key(side + (i + 6), 359, p - 22, 36, 44, "", {
        r: 5,
        grip: true,
        px: 4,
        py: 3.8,
      });
      key(side + (15 - i), p - 22, 359, 44, 36, "", {
        r: 5,
        grip: true,
        px: 3.8,
        py: 4,
      });
      key(side + (20 - i), 5, p - 22, 36, 44, "", {
        r: 5,
        grip: true,
        px: 4,
        py: 3.8,
      });
    }
    if (focusSide) txt(35, 23, idx ? "R MFD" : "L MFD", 14, A, 59);
  });
}
// Text-only indications have no position. Match only when the displayed
// labels are unambiguous, never by matching the indices of two different feeds.
/** @param {F16State | null} data */
function rwrTracks(data) {
  const labels = Object.values(data?.rwr || {}).filter(Boolean);
  let mode = data?.rwrMode || "";
  if (!data?.rwrSource) {
    const i = labels.findIndex((s) => s === "S" || s === "L");
    if (i >= 0) mode = labels.splice(i, 1)[0];
  }
  const bearings = Object.values(data?.contacts || {}).filter(
    (e) => Number.isFinite(e?.az) && Math.abs(e.az) <= Math.PI * 2 + 0.001,
  );
  const uniform = new Set(labels).size === 1;
  const hinted = bearings.map((e) => e.code || "");
  const sortedLabels = [...labels].sort();
  const match =
    labels.length === bearings.length &&
    (uniform ||
      (hinted.every(Boolean) &&
        [...hinted].sort().every((v, i) => v === sortedLabels[i])));
  const tracks = bearings.map(({ az, power, signal, code }) => {
    const r =
      95 -
      56 *
        (typeof power === "number" && Number.isFinite(power)
          ? bounded(power)
          : 0);
    return {
      x: Math.sin(az) * r,
      y: -Math.cos(az) * r,
      signal,
      label: match ? (uniform ? String(labels[0]) : code) : "",
    };
  });
  return { tracks, mode, unplaced: match ? [] : labels };
}

/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 */
function rwr(x, y, w, h) {
  local(x, y, 1, () => {
    face(w, h);
    txt(36, 24, "RWR", 15, M);
    if (atlas) for (const sx of [18, w - 18]) screw(sx, h - 18, 8);
    const { tracks, mode, unplaced } = rwrTracks(state);
    const rows = Math.ceil(unplaced.length / 8);
    const space = rows ? 16 + 18 * rows : 0;
    const r = Math.min(w / 2 - 13, (h - space) / 2 - 9);
    if (rows) {
      const y = h - space + 4;
      const width = (w - 128) / 8;
      txt(68, y + 8, tracks.length ? "UNPAIRED" : "NO BRG", 13, Y);
      unplaced.forEach((s, i) =>
        txt(
          118 + (i % 8) * width,
          y + 8 + Math.floor(i / 8) * 18,
          s,
          15,
          G,
          width - 2,
        ),
      );
    }
    local(w / 2, (h - space) / 2, r / 115, () => {
      circ(0, 0, 115, "#07110e", "#364a46", 2);
      for (const i of [110, 57, 15]) circ(0, 0, i, null, "#57865c", 0.95);
      g.save();
      for (let i = 0; i < 12; i++) {
        line(0, -110, 0, i % 3 ? -103 : -99, "#a0e28a", 1.4);
        g.rotate(Math.PI / 6);
      }
      g.restore();
      line(0, -9, 0, 9, G, 1.6);
      line(-8, 0, 8, 0, G, 1.6);
      line(-4, 7, 4, 7, G, 1.6);
      if (mode) txt(12, 11, mode, 12, G, 14);
      for (const { x, y, signal, label } of tracks) {
        const locked = signal === "lock",
          launch = signal === "missile_radio_guided";
        if (locked)
          path(
            [
              [x, y - 14],
              [x + 15, y],
              [x, y + 14],
              [x - 15, y],
              [x, y - 14],
            ],
            null,
            G,
            1.5,
          );
        if (launch) circ(x, y, 14, null, G, 1.5);
        if (label) txt(x, y, label, 15, G, 21);
        else if (launch) tri(x, y, true, G, 8);
        else if (signal === "track_while_scan")
          rect(x - 5, y - 5, 10, 10, null, 0, G, 1.6);
        else circ(x, y, 4, signal === "scan" ? null : G, G, 1.6);
      }
      if (
        !tracks.length &&
        !unplaced.length &&
        !state?.contacts &&
        state?.rwrSource !== "empty"
      )
        txt(0, -40, "NO TWS DATA", 12, M);
    });
  });
}
function ehsi() {
  local(414, 578, 1, () => {
    face(372, 250);
    rect(5, 5, 362, 240, "#04090d", 6);
    // Uniform inset leaves all four EHSI edge labels inside the bezel.
    g.save();
    g.beginPath();
    g.rect(5, 5, 362, 240);
    g.clip();
    instrument(2, 70, 9, 232);
    g.restore();
    key("M", 313, 184, 49, 53, "M", { font: 24, px: 2, py: 4 });
  });
}
// mainpanel_init.lua: arguments 613 and 614 use a non-linear transfer
// function. The scale is in hundreds, the totalizer is in pounds.
const aftColor = "#ff6861";
/** @param {F16Args} data */
function fuelReadings(data) {
  const digits = [data.ten ?? NaN, data.one ?? NaN, data.hundreds ?? NaN];
  const selector = data.selector ?? NaN;
  const sel = Number.isFinite(selector) ? Math.round(selector * 10) : null;
  return {
    sel,
    total: digits.every((v) => Number.isFinite(v) && v >= 0 && v <= 1)
      ? digits.map((v) => Math.floor(v * 10 + 1e-5) % 10).join("") + "00"
      : "-----",
    // EXT CTR assigns the forward pointer to the center tank. The A/L
    // pointer remains visible at zero. Follow DCS, including during test.
    left: gauge(data.left),
    right: gauge(data.right),
  };
}
/**
 * @param {number} pounds
 * @returns {number}
 */
function fuelAngle(pounds) {
  return (-126 + pounds * 0.06) * rad;
}
/**
 * @param {number} x
 * @param {number} y
 * @param {number} w
 * @param {number} h
 */
function fuel(x, y, w, h) {
  local(x, y, 1, () => {
    face(w, h);
    const { sel, total, left, right } = fuelReadings(state?.args || {});
    const wing = sel === 4;
    local(w * 0.279, h / 2, Math.min(w * 0.265, h / 2 - 8) / 106, () => {
      circ(0, 0, 105, "#080d11", "#41505c", 1.3);
      circ(0, 0, 100, null, "#283640");
      for (let i = 0; i <= 42; i++) {
        g.save();
        g.rotate(fuelAngle(i * 100));
        line(0, -96, 0, i % 5 ? -89 : -82, W, i % 5 ? 1.25 : 2.6);
        g.restore();
      }
      // The longer, wider A/L needle remains visible under F/R at equal values.
      /**
       * @param {number | null} value
       * @param {string} c
       * @param {number} width
       * @param {number} len
       */
      function needle(value, c, width, len) {
        if (typeof value !== "number" || !Number.isFinite(value)) return;
        g.save();
        g.rotate(fuelAngle(value));
        path(
          [
            [-width, 1],
            [-width * 0.81, -len + 15],
            [0, -len],
            [width * 0.81, -len + 15],
            [width, 1],
          ],
          c,
          "#070a0c",
          0.6,
        );
        g.restore();
      }
      needle(left, aftColor, 6, 92);
      needle(right, W, 3.5, 86);
      for (let i = 0; i <= 40; i += 5) {
        const a = fuelAngle(i * 100),
          x = Math.sin(a) * 72,
          y = -Math.cos(a) * 72;
        rect(x - (i ? 9 : 5), y - 7, i ? 18 : 10, 14, "#080d11", 2);
        txt(x, y, String(i), 14, W);
      }
      circ(0, 0, 10, "#222c35", "#556572");
      circ(0, 0, 5, "#070b10");
      txt(0, 28, "× 100 LB", 11.5, M, 48);
      rect(-50, 39, 100, 32, "#020406", 3, "#34414b");
      for (let n = 0; n < 5; n++) {
        if (n) line(n * 20 - 50, 41, n * 20 - 50, 69, "#26313b");
        txt(n * 20 - 40, 55, total[n], 26, W, 19, mono);
      }
      txt(0, 83, "TOTAL LB", 12, M);
    });
    const mid = w * 0.77,
      a = w * 0.56,
      z = w * 0.42;
    /**
     * @param {number} y
     * @param {string} name
     * @param {number | null} value
     * @param {string} c
     */
    const row = (y, name, value, c) => {
      txt(a + 5, y, name, 16, c, 50, sans, 700, "left");
      txt(a + z - 8, y, pretty(value), 28, c, 96, mono, 700, "right");
    };
    if (wing) {
      row(h * 0.128, "A/L", left, aftColor);
      row(h * 0.29, "F/R", right, W);
    } else if (sel === 5) {
      txt(mid, h * 0.115, "F/R   CENTERLINE", 14, M, z - 8);
      txt(mid, h * 0.27, pretty(right), 31, W, 118, mono);
    } else {
      txt(
        mid,
        h * 0.084,
        sel === null ? "—" : ["TEST", "NORM", "RSVR", "INT WING"][sel] || "—",
        13,
        M,
      );
      row(h * 0.2, "A/L", left, aftColor);
      row(h * 0.332, "F/R", right, W);
    }
    line(a, h * 0.401, a + z, h * 0.401, B);
    key("wing", a, h * 0.459, z - 4, h * 0.222, "EXT WING", {
      on: wing,
      font: 17,
    });
    key("center", a, h * 0.719, z - 4, h * 0.222, "EXT CTR", {
      on: sel === 5,
      font: 17,
    });
  });
}
// Remember the transformed destination rectangles; incoming frames only
// update instrument glass. Never repaint the hardware at video frequency.
/** @type {F16VideoArea[]} */
const videoAreas = [];
/**
 * @param {number} idx
 * @param {number} x
 * @param {number} y
 * @param {number} size
 * @param {number} [bleed]
 */
function instrument(idx, x, y, size, bleed = 0) {
  videoAreas.push({ idx, x, y, size, bleed, matrix: g.getTransform() });
  drawArea(videoAreas[videoAreas.length - 1]);
}
/** @param {F16VideoArea} area */
function drawArea({ idx, x, y, size, bleed, matrix }) {
  g.save();
  g.setTransform(matrix);
  g.beginPath();
  g.rect(x, y, size, size);
  g.clip();
  tile(idx, x - bleed, y - bleed, size + 2 * bleed);
  g.restore();
}
function draw() {
  videoAreas.length = 0;
  g.fillStyle = "#06090c";
  g.fillRect(0, 0, 1200, 834);
  hit.length = 0;
  if (focusSide === "ICP") fullICP();
  else if (!focusSide) {
    pair(6, 0);
    ded(414, 6, 372, 156);
    pair(794, 2);
    mfd(6, 170, 400, 0);
    icp();
    mfd(794, 170, 400, 1);
    rwr(6, 578, 400, 250);
    ehsi();
    fuel(794, 578, 400, 250);
  } else {
    mfd(6, 6, 822, focusSide === "R" ? 1 : 0);
    ded(836, 6, 358, 156);
    rwr(836, 170, 358, 400);
    fuel(836, 578, 358, 250);
  }
}
/**
 * @param {number | null | undefined} value
 * @returns {number | null}
 */
function gauge(value) {
  if (
    typeof value !== "number" ||
    !Number.isFinite(value) ||
    value < -0.00001 ||
    value > 0.84001
  )
    return null;
  value = Math.min(0.84, Math.max(0, value));
  const marks = [0, 0.1, 0.2, 0.301, 0.401, 0.502, 0.603, 0.702, 0.801, 0.84];
  const upper = marks.findIndex((mark) => mark >= value);
  if (upper < 0) return null;
  if (upper === 0) return 0;
  const fraction =
    (value - marks[upper - 1]) / (marks[upper] - marks[upper - 1]);
  return (
    Math.round(
      ((upper - 1) * 500 + fraction * (upper === 9 ? 200 : 500)) / 10,
    ) * 10
  );
}
/**
 * @param {string} key
 * @param {"press" | "release"} action
 * @returns {boolean}
 */
function send(key, action) {
  if (!socket?.isOpen() || (!state && action === "press")) return false;
  socket.send({ type: "f16c", key, action });
  return true;
}
/** @param {string} id */
function pulse(id) {
  if (pulseTimers.has(id)) {
    clearTimeout(pulseTimers.get(id));
    send(id, "release");
  }
  if (send(id, "press"))
    pulseTimers.set(
      id,
      setTimeout(() => {
        pulseTimers.delete(id);
        send(id, "release");
      }, 75),
    );
}
/**
 * @param {number} n
 * @param {number} i
 */
function selectSwitch(n, i) {
  if (!send(switchKeys[n] + (i + 1), "press")) return;
  const r = { index: i, failed: false };
  requested.set(n, r);
  setTimeout(() => {
    if (requested.get(n) !== r) return;
    r.failed = true;
    draw();
    setTimeout(() => {
      if (requested.get(n) === r) {
        requested.delete(n);
        draw();
      }
    }, 1600);
  }, 850);
  return true;
}
function releaseAll() {
  resetWheels();
  for (const a of pressed.values()) a.releaseButton?.(true);
  pressed.clear();
  pending.fill(null);
  lastTap = null;
  for (const [id, t] of pulseTimers) {
    clearTimeout(t);
    send(id, "release");
  }
  pulseTimers.clear();
  draw();
}
function clearPanel() {
  releaseAll();
  requested.clear();
  state = null;
  discardFrame("WAITING FOR VIDEO");
}
/**
 * @param {MouseEvent} e
 * @returns {[number, number]}
 */
function point(e) {
  const b = canvas.getBoundingClientRect();
  return [
    ((e.clientX - b.left) * 1200) / b.width,
    ((e.clientY - b.top) * 834) / b.height,
  ];
}
/**
 * @param {[number, number]} position
 * @returns {F16Hit | undefined}
 */
function lookup([x, y]) {
  return hit.find(
    (b) => x >= b.x && x < b.x + b.w && y >= b.y && y < b.y + b.h,
  );
}
// Switches latch as soon as the finger moves a detent. A short vertical
// flick advances one step even if it ends inside the starting hit box.
/**
 * @param {F16Contact} a
 * @param {[number, number]} p
 * @param {boolean} [release]
 */
function moveSwitch(a, [x, y], release = false) {
  if (a.sw == null || a.idx == null) return;
  const dx = x - a.p[0],
    dy = y - a.p[1];
  if (x < a.x || x >= a.x + a.w) {
    pending[a.sw] = null;
    return;
  }
  const last = a.sw === 3 ? 1 : 2;
  let target = a.idx;
  if (Math.abs(dy) >= 12 && Math.abs(dy) > Math.abs(dx)) {
    const row = a.idx + Math.floor((y - a.y) / a.h);
    target = Math.max(
      0,
      Math.min(last, row === a.idx ? a.idx + Math.sign(dy) : row),
    );
  } else if (a.latched != null) {
    // Ignore lift jitter after a flick unless the finger returns to origin.
    target = Math.abs(dy) <= 5 && !release ? a.idx : a.latched;
  }
  pending[a.sw] = target;
  if (target === a.latched || (!release && target === (a.latched ?? a.idx)))
    return;
  if (selectSwitch(a.sw, target)) a.latched = target;
}
canvas.addEventListener("pointerdown", (e) => {
  const p = point(e),
    b = lookup(p);
  if (!b) return;
  if (b.screen == null) lastTap = null;
  if (
    Array.from(pressed.values()).some(
      (v) => v.id === b.id || (v.sw != null && v.sw === b.sw),
    )
  )
    return;
  canvas.setPointerCapture(e.pointerId);
  /** @type {F16Contact} */
  const contact = { ...b, p };
  pressed.set(e.pointerId, contact);
  if (b.pad != null) startPad(contact);
  else if (b.sw != null && b.idx != null) pending[b.sw] = b.idx;
  else if (b.lever) contact.value = null;
  else if (b.wheel) {
    b.wheel.start(p[1]);
  } else if (b.id === "expand") {
    // Local navigation only. Never send this button to DCS.
  } else if (b.screen == null) {
    if (
      [
        "wing",
        "center",
        "driftOn",
        "driftOff",
        "gainUp",
        "gainMid",
        "gainDown",
      ].includes(b.id)
    )
      send(b.id, "press");
    else {
      // Canvas supplies hit testing. Use the shared momentary button contract
      // for OSBs and keypad keys, including cancellation and focus loss.
      let held = false;
      const button = buttonHandlers((state) => {
        if (state === "down") held = send(b.id, "press");
        else if (held) {
          held = false;
          send(b.id, "release");
        }
      });
      contact.releaseButton = (cancelled) => button.onRelease?.("center", e, cancelled);
      button.onPress?.("center", e);
    }
    clearTimeout(flashes.get(b.id));
    flashes.set(
      b.id,
      setTimeout(() => {
        flashes.delete(b.id);
        draw();
      }, 125),
    );
  }
  draw();
});
canvas.addEventListener(
  "wheel",
  (e) => {
    if (e.ctrlKey || focusSide !== "ICP") return;
    const drum = lookup(point(e))?.wheel;
    if (!drum) return;
    e.preventDefault();
    if (drum.dragging || !e.deltaY) return;
    drum.sync(performance.now());
    if (drum.frame) drum.stop();
    drum.step(Math.sign(e.deltaY));
  },
  { passive: false },
);
canvas.addEventListener("pointermove", (e) => {
  const a = pressed.get(e.pointerId);
  if (a?.lever) {
    const dy = a.p[1] - point(e)[1];
    a.value = Math.abs(dy) > 14 ? Math.sign(dy) : 0;
    draw();
    return;
  }
  if (a?.wheel) {
    a.wheel.move(point(e)[1]);
    return;
  }
  if (a?.pad != null) {
    updatePad(a, point(e));
    draw();
    return;
  }
  if (!a || a.sw == null) return;
  moveSwitch(a, point(e));
  draw();
});
/**
 * @param {PointerEvent} e
 * @param {boolean} cancel
 */
function end(e, cancel) {
  const a = pressed.get(e.pointerId);
  if (!a) return;
  pressed.delete(e.pointerId);
  const [x, y] = point(e),
    b = lookup([x, y]);
  if (a.lever) {
    if (!cancel && Math.abs(x - a.p[0]) < 60) {
      const dy = a.p[1] - y;
      const id = a.lever[Math.abs(dy) > 14 ? 1 - Math.sign(dy) : 1];
      if (id === "warn") pulse(id);
      else send(id, "press");
    }
  } else if (a.wheel) {
    a.wheel.end(y, a.y + a.h / 2, cancel);
  } else if (a.id === "expand") {
    if (!cancel && b?.id === "expand" && !pressed.size) {
      if (focusSide === "ICP") resetWheels();
      focusSide = focusSide === "ICP" ? "" : "ICP";
      lastTap = null;
    }
  } else if (a.pad != null) {
    finishPad(a, [x, y], cancel);
  } else if (a.sw != null) {
    if (!cancel) moveSwitch(a, [x, y], true);
    pending[a.sw] = null;
  } else if (a.releaseButton) {
    a.releaseButton(cancel);
  } else if (!cancel && a.id === b?.id) {
    if (
      !pressed.size &&
      a.screen != null &&
      Math.hypot(x - a.p[0], y - a.p[1]) < 24
    ) {
      if (
        lastTap?.id === a.id &&
        e.timeStamp - lastTap.t < 350 &&
        Math.hypot(x - lastTap.x, y - lastTap.y) < 40
      ) {
        focusSide = focusSide ? "" : a.screen ? "R" : "L";
        lastTap = null;
      } else lastTap = { id: a.id, t: e.timeStamp, x, y };
    }
  }
  draw();
}
canvas.addEventListener("pointerup", (e) => end(e, false));
canvas.addEventListener("pointercancel", (e) => end(e, true));
canvas.addEventListener("lostpointercapture", (e) => end(e, true));
canvas.addEventListener("contextmenu", (e) => e.preventDefault());
canvas.addEventListener(
  "mousemove",
  (e) => (canvas.style.cursor = lookup(point(e)) ? "pointer" : "default"),
);
window.addEventListener("blur", releaseAll);
/** @type {WebSocket | null} */
let videoSocket = null;
let noStream = false;
function pausePanel() {
  clearPanel();
  videoSocket?.close();
  socket?.close();
  socket = null;
  noStream = false;
}
function resumePanel() {
  if (document.hidden) return;
  connect();
  connectVideo();
}
window.addEventListener("pagehide", pausePanel);
window.addEventListener("pageshow", resumePanel);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) pausePanel();
  else resumePanel();
});
let insets = [0, 0];
/** @type {ImageBitmap | null} */
let strip = null;
let feedStatus = "WAITING FOR VIDEO";

/** @param {string} message */
function discardFrame(message) {
  strip?.close?.();
  strip = null;
  feedStatus = message;
  draw();
}

function connectVideo() {
  if (
    document.hidden ||
    noStream ||
    (videoSocket && videoSocket.readyState !== WebSocket.CLOSED)
  )
    return;
  const stream = (videoSocket = new WebSocket(
    window.GlassPad.getWsUrl("/aircraft/f16c/ws/stream"),
  ));
  /** @type {number | undefined} */
  let watchdog;
  function next() {
    if (stream.readyState !== WebSocket.OPEN) return;
    stream.send("next");
    watchdog = setTimeout(() => {
      discardFrame("VIDEO TIMEOUT");
      stream.close();
    }, 3000);
  }
  stream.onopen = next;
  /** @param {MessageEvent<string | Blob>} event */
  stream.onmessage = async ({ data }) => {
    try {
      if (typeof data === "string") {
        if (data.startsWith("insets:")) {
          insets = data.slice(7).split(",").map(Number);
          return;
        }
        if (data !== "unchanged") discardFrame(data);
      } else {
        const frame = await createImageBitmap(data);
        if (
          frame.height !== frame.width * 3 ||
          stream.readyState !== WebSocket.OPEN
        ) {
          frame.close();
          stream.close();
          return;
        }
        strip?.close?.();
        strip = frame;
        if (state) videoAreas.forEach(drawArea);
      }
      clearTimeout(watchdog);
      next();
    } catch {
      stream.close();
    }
  };
  stream.onclose = () => {
    clearTimeout(watchdog);
    discardFrame(noStream ? "CONTROLS ONLY" : "VIDEO OFFLINE");
    setTimeout(connectVideo, 1200);
  };
}

/**
 * @param {number} index
 * @param {number} x
 * @param {number} y
 * @param {number} size
 */
function tile(index, x, y, size) {
  if (strip && state) {
    const edge = strip.width;
    const pad = insets[index] || 0;
    g.drawImage(
      strip,
      pad,
      index * edge + pad,
      edge - 2 * pad,
      edge - 2 * pad,
      x,
      y,
      size,
      size,
    );
  } else {
    const status = state
      ? feedStatus
      : socket?.isOpen()
        ? "WAITING FOR F-16C"
        : "OFFLINE";
    txt(x + size / 2, y + size / 2, status, 15, M, size - 12);
  }
}
function connect() {
  if (document.hidden || socket) return;
  socket = window.GlassPad.createSocket("/aircraft/f16c/ws", {
    onOpen: draw,
    /** @param {F16State} data */
    onMessage(data) {
      if (data.native_strip === false && !noStream) {
        noStream = true;
        videoSocket?.close();
        discardFrame("CONTROLS ONLY");
      }
      if (data.type !== "f16c" || !data.connected) {
        if (state) clearPanel();
        return;
      }
      state = data;
      for (const [i, r] of requested)
        if (1 - Math.round(Number(data.args?.[switchKeys[i]])) === r.index)
          requested.delete(i);
      clearTimeout(timeout);
      timeout = setTimeout(clearPanel, 2600);
      draw();
    },
    onClose() {
      clearTimeout(timeout);
      clearPanel();
    },
  });
  socket.connect();
}
connect();
draw();
connectVideo();
