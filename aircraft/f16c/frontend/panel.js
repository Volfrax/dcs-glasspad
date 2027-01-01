import {
  initialStyle,
  setupAppearance,
  keyLayers,
  updateCounters,
} from "./appearance.js";
import { mount, mountDefault, sync } from "/static/shared/primitives.js";
const canvasEl = document.querySelector("canvas");
if (!(canvasEl instanceof HTMLCanvasElement))
  throw new Error("F-16C panel canvas is missing");
const context = canvasEl.getContext("2d");
if (!context) throw new Error("F-16C panel 2D context is unavailable");
const canvas = canvasEl;
const g = context;
g.scale(2, 2);
let classic = false,
  clean = false,
  standard = false,
  atlas = false,
  revision = 0;
const hardware = new Image();
hardware.src = "/aircraft/f16c/static/hardware.png";
let W = "#fff1d6",
  M = "#d8ccb3",
  A = "#b9e09c";
const Y = "#ffbc67",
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
let missingSince = 0;
let videoGap = 0;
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
/** @type {Map<string, number>} */
const pulseTimers = new Map();
/** @type {Set<string>} */
const pressed = new Set();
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
  const requested = revision;
  const img = new Image();
  img.src = "/static/textures/" + source + ".jpg?v=3";
  await img.decode();
  if (requested !== revision) return;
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
    ctx.fillStyle = standard
      ? "#2028262e"
      : classic
        ? { panel: "#3d383431", key: "#918b8295", round: "#514e4b76" }[part]
        : { panel: "#4c566044", key: "#89929b8a", round: "#65717e70" }[part];
    ctx.fillRect(0, 0, size * 2, size * 2);
    paint[part] = swatch;
  }
  draw();
}
/** Repaint locally and preserve the current video socket and layout.
 * @param {string} style */
function applyStyle(style) {
  const ticket = ++revision;
  classic = style === "classic";
  clean = style === "clean";
  standard = style === "standard";
  atlas = false;
  W = classic ? "#fff1d6" : "#f3f5f0";
  M = classic ? "#d8ccb3" : standard ? "#ced4ce" : "#adbdc6";
  A = classic || standard ? "#b9e09c" : "#6bdef7";
  Object.assign(paint, { panel: "#303845", key: "#596471", round: "#3a444e" });
  document.documentElement.dataset.skin = style;
  unmountLayout();
  draw();
  if (clean) return;
  if (classic)
    hardware
      .decode()
      .then(() => {
        if (ticket === revision) {
          atlas = true;
          draw();
        }
      })
      .catch(() => {});
  void coat("panel_metal_weathered", 480, {
    panel: classic ? "#888279" : standard ? "#7e8781" : "#687887",
  }).catch(() => {});
  void coat("key_powder_coat", 320, { key: "#b7d8df", round: "#91a8b4" }).catch(
    () => {},
  );
}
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
  const layered = standard && id !== "expand";
  zone(
    id,
    x - px,
    y - py,
    w + 2 * px,
    h + 2 * py,
    layered
      ? {
          cap: {
            label,
            on,
            circle,
            grip,
            dx: (100 * px) / (w + 2 * px),
            dy: (100 * py) / (h + 2 * py),
            caption: opt.caption,
            direction: opt.direction,
          },
        }
      : {},
  );
  if (layered) {
    if (id === "wing" || id === "center")
      document
        .querySelector('[data-gp-id="' + id + '"]')
        ?.classList.toggle("lit-key", on);
    return;
  }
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
  return flashes.has(id) || pressed.has(id);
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
          pos = positions.get(switchKeys[n]) ?? null,
          color = n >= 2 && pos === 0 ? Y : A;
        const inset = n > 1 ? 65 : 42;
        line(15, 19, 100 - inset, 19, "#52616e");
        line(100 + inset, 19, 185, 19, "#52616e");
        txt(100, 19, title, 15, M);
        const d = list.length === 3 ? 39 : 56;
        list.forEach((s, i) => {
          const y = 92 + (i - (list.length - 1) / 2) * d,
            on = i === pos;
          zone(switchKeys[n] + (i + 1), 64, y - d / 2, 134, d, {
            detent: [switchKeys[n], i],
          });
          if (on)
            rect(
              70,
              y - 16,
              117,
              32,
              color === Y ? "#4a3521" : classic ? "#273929" : "#163541",
              5,
              on && color === Y ? "#a3743f" : classic ? "#58624a" : "#285565",
            );
          line(55, y, 65, y, on ? color : "#60707d", on ? 2.4 : 1.2);
          txt(128, y, s, on ? 17 : 16, on ? color : "#d2dce2", 111);
        });
        const known =
          pos !== null &&
          Number.isInteger(pos) &&
          pos >= 0 &&
          pos < list.length;
        zone(switchKeys[n], 4, 32, 60, 120, { shaft: switchKeys[n] });
        if (!known) txt(34, 131, "—", 14, M);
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
  if (standard) return;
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
    rocker(hatDir || glow);
    zone("dobber", -60, -60, 120, 120, { pad: true });
  });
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
      { circle: true, font: 15, px: 4, py: 4, caption: "COM" },
    );
    if (!standard && i < 2) {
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
      caption: s,
      direction: { 2: "N", 4: "W", 6: "E", 8: "S", 0: "–" }[code],
      font: full ? 15 : 16,
      px: full ? 5 : 6,
      py: full ? 5 : 3.8,
    });
    if (!standard && !act) {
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
  zone(up + "Rocker", x, y, w, h, { rocker: [up, dn] });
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
/** @param {number} v */
const bounded = (v) => Math.max(0, Math.min(1, v));
const travel = 220;
/** @type {Map<string, number>} */
const wheelValues = new Map();
/** @param {F16WheelId} id @param {number} x @param {number} y */
function wheel(id, x, y) {
  zone(id, x - 5, y - 4, 40, 111, { wheel: id });
  const value = wheelValues.get(id) ?? bounded(state?.args?.[id] ?? 0);
  const active = pressed.has(id);
  g.save();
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

  labels.forEach((s, i) => {
    const cx = x + (i === 1 ? (arg === "gain" ? 27 : 38) : 0),
      cy = y + (i - 1) * shift;
    const w = i === 1 ? 25 : arg === "gain" ? 43 : 68;
    zone(ids[i], cx - w / 2, cy - 10.5, w, 21, { detent: [arg, i] });
    txt(cx, cy, s, 12, down(ids[i]) ? A : W, w);
  });
  zone(arg, x - 12, y - 14, 24, 28, { shaft: arg });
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
  const helmet = !!data?.rwrGeometry || data?.rwrSource === "hmd";
  const tracks = [];
  if (data?.rwrSource === "restricted")
    return { tracks: [], mode, unplaced: [] };
  const uniform =
    labels.length === bearings.length &&
    new Set(labels).size === 1 &&
    bearings.every((e) => !e.code || e.code === labels[0]);
  // Independent lists can be reordered and contain the same emitter type
  // several times. Consume only one matching label per bearing.
  for (const { az, power, signal, code, primary, radius, caret } of bearings) {
    const at = code ? labels.indexOf(code) : uniform && !helmet ? 0 : -1;
    if (helmet && at < 0) continue;
    const label = at >= 0 ? labels.splice(at, 1)[0] : "";
    const r = helmet
      ? (data.rwrGeometry && typeof radius === "number" && Number.isFinite(radius) ? radius : 85)
      : 95 -
        56 *
          (typeof power === "number" && Number.isFinite(power)
            ? bounded(power)
            : 0);
    tracks.push({
      x: Math.sin(az) * r,
      y: -Math.cos(az) * r,
      signal,
      label,
      caret,
      primary: helmet && !!primary,
    });
  }
  return { tracks, mode, unplaced: labels };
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
    updateCounters(state, x, y, w, h);
    if (h <= 250) txt(36, 24, "RWR", 15, M);
    else txt(w / 2, 30, "RWR", 17, M);
    if (atlas) for (const sx of [18, w - 18]) screw(sx, h - 18, 8);
    const { tracks, mode, unplaced } = rwrTracks(state);
    // Keep the instrument scale fixed while bearings are acquired.
    const header = h > 250 ? 64 : 0;
    const space = 0;
    const r = Math.min(w / 2 - 13, (h - header) / 2 - 9);
    if (unplaced.length && !tracks.length && !state?.rwrGeometry && missingSince &&
        performance.now()-missingSince>1250) {
      txt(39, h <= 250 ? 47 : 30, "NO BRG", 12, Y);
    }
    local(w / 2, (h + header - space) / 2, r / 115, () => {
      circ(0, 0, 115, "#07110e", "#364a46", 2);
      // The engraved reticle stays fixed, even when several emitters coincide.
      const ink = "#63806c";
      for (const i of [57, 19]) circ(0, 0, i, null, ink, .9);
      g.save();
      for (let i=0;i<24;i++) {
        line(0,-108,0,i%6 ? -98 : 0,ink,.95);
        g.rotate(Math.PI/12);
      }
      g.restore();
      for (const k of [-1,1]) {
        line(0,8*k,0,18*k,G,2);
        line(8*k,0,18*k,0,G,2);
      }
      if (mode) txt(12, 11, mode, 12, G, 14);
      const outlines = state?.rwrGeometry ? state.rwrOverlays : null;
      // A diamond with half-diagonal d encloses a square of side d
      // and a circle of radius d / sqrt(2).
      const d = 22, ring = d / Math.SQRT2;
      /** @param {number} x @param {number} y */
      function diamond(x,y) {
        path([[x,y-d],[x+d,y],[x,y+d],[x-d,y],[x,y-d]],null,G,1.5);
      }
      for (const {kind,x,y} of outlines || []) {
        if (kind==="diamond") diamond(x,y);
        if (kind==="circle") circ(x,y,ring,null,G,1.5);
        if (kind==="square") rect(x-d/2,y-d/2,d,d,null,0,G,1.5);
      }
      for (const {x,y,label,caret,signal,primary} of tracks) {
        if (typeof caret === "number" && Number.isFinite(caret)) {
          line(x-5,y-caret+2,x,y-caret-1,G,1.6);
          line(x,y-caret-1,x+5,y-caret+2,G,1.6);
        }
        if (!outlines && (primary || signal==="lock")) diamond(x,y);
        const launch=signal==="missile_radio_guided";
        if (launch) circ(x,y,ring,null,G,1.5);
        if (label) txt(x,y,label,14,G,20);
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
  mountLayout();
  appearance.hidden = !!focusSide;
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
// Aircraft skin and DCS command adapter. Shared primitives own pointer capture,
// changes of direction, cancellation, switch thresholds and wheel inertia.
const controls = document.getElementById("controls");
if (!controls) throw new Error("Missing control layer");
/** @type {Map<F16Lever, number>} */
const positions = new Map();
/** @type {Map<F16Lever, PrimitiveSync<number>>} */
const bindings = new Map();
/** @type {Array<() => void>} */
const cleanup = [];
/** @type {Array<() => void>} */
const feedback = [];
/** @type {Set<string>} */
const held = new Set();
/** @type {F16PadDir} */
let hatDir = "";
/** @type {string | null} */
let layout = null;
let redraw = 0;
/** Coalesce gesture and telemetry redraws without rebuilding active controls. */
function invalidate() {
  if (!redraw)
    redraw = requestAnimationFrame(() => {
      redraw = 0;
      draw();
    });
}

/** Keep brief taps visible for a minimum of 125 ms, independent of DCS latency.
 * @param {string} id @param {boolean} active */
function highlight(id, active) {
  if (active) {
    pressed.add(id);
    clearTimeout(flashes.get(id));
    flashes.set(
      id,
      setTimeout(() => {
        flashes.delete(id);
        invalidate();
      }, 125),
    );
  } else pressed.delete(id);
  invalidate();
}

/** Release only contacts whose press reached the control socket.
 * @param {string} id @param {boolean} active */
function momentary(id, active) {
  highlight(id, active);
  if (active) {
    if (send(id, "press")) held.add(id);
  } else if (held.delete(id)) send(id, "release");
}

/** Share one optimistic position between the shaft, label shortcuts and DCS.
 * @param {HTMLButtonElement} el @param {F16Lever} id */
function mountLever(el, id) {
  const stops = id === "laser" ? ["up", "down"] : ["up", "center", "down"];
  const commands = hit.filter((b) => b.detent?.[0] === id).map((b) => b.id);
  Object.assign(el.dataset, {
    gpType: "switch",
    gpCenter: String(stops.length === 3),
    gpState: stops[1],
  });
  el.className = "gp-layered metal-toggle";
  if (id === "drift" || id === "gain") el.classList.add("aux");
  const dir = "/static/shared/assets/metal_toggle/";
  el.innerHTML =
    '<img class="gp-svg-layer gp-layer-bg" draggable="false" alt="" src="' +
    dir +
    'base.svg">' +
    stops
      .map(
        (stop) =>
          '<img class="gp-svg-layer gp-layer-shaft" draggable="false" alt="" data-gp-position="' +
          stop +
          '" src="' +
          dir +
          "shaft-" +
          stop +
          '.svg">',
      )
      .join("");
  const handle = mount(el, {
    onSelect(value) {
      if (!state || typeof value !== "string") return;
      const index = stops.indexOf(value);
      if (index >= 0) position.request(index);
    },
  });
  if ("isMoving" in handle) throw new Error("Expected a switch");
  /** @type {PrimitiveSync<number>} */
  const position = sync({
    initial: -1,
    mode: "optimistic",
    timeoutMs: 850,
    render(index) {
      el.classList.toggle("unknown", index < 0);
      handle.setState({ state: stops[index] ?? stops[1] });
      if (positions.get(id) === index) return;
      positions.set(id, index);
      invalidate();
    },
    send(index) {
      const key = commands[index];
      if (key === "warn") {
        pulse(key);
        setTimeout(() => position.cancel(), 125);
      } else if (key) send(key, "press");
    },
  });
  bindings.set(id, position);
  feedback.push(() => {
    const value = state?.args?.[id];
    const index = typeof value === "number" ? 1 - Math.round(value) : -1;
    position.receive(stops[index] ? index : -1);
  });
  cleanup.push(position.dispose);
}

/** Feed bounded wheel motion to the absolute 0–1 ICP axis.
 * @param {HTMLButtonElement} el @param {F16WheelId} id */
function mountWheel(el, id) {
  Object.assign(el.dataset, {
    gpType: "scroll_wheel",
    gpMode: "bounded",
    gpMin: "0",
    gpMax: "1",
    gpTravel: String(travel),
    gpStep: String(travel * 0.05),
    gpFlush: "40",
    gpSettle: "300",
  });
  let live = true;
  // The shared wheel handles motion and braking. Preserve the F-16 half-tap
  // shortcut only for stationary contacts that did not interrupt coasting.
  let tap = false;
  let lastAxis = NaN;
  /** Ignore the bounded wheel's forced final flush if already delivered.
   * @param {number} value */
  function sendAxis(value) {
    if (!live || !state || !socket?.isOpen() || lastAxis === value) return;
    lastAxis = value;
    socket.send({ type: "axis", key: id, value });
  }
  el.addEventListener("pointerdown", (ev) => {
    if ("isMoving" in wheel && !wheel.isMoving()) tap = ev.button === 0;
  });
  el.addEventListener("pointermove", () => {
    tap = false;
  });
  const wheel = mount(el, {
    onLocalValue(value) {
      if (!live) return;
      wheelValues.set(id, value);
      invalidate();
    },
    onDelta(motion) {
      if ("value" in motion) sendAxis(motion.value);
    },
    onInteractStart() {
      if (live) highlight(id, true);
    },
    onInteractStop() {
      if (live) highlight(id, false);
    },
  });
  if (!("isMoving" in wheel)) throw new Error("Expected a wheel");
  el.addEventListener("pointerup", (ev) => {
    if (!live || !tap || wheel.isMoving() || !state || !socket?.isOpen())
      return;
    tap = false;
    const box = el.getBoundingClientRect();
    const direction = ev.clientY < box.top + box.height / 2 ? 1 : -1;
    const value = Number(
      bounded((wheelValues.get(id) ?? 0) + direction * 0.05).toFixed(4),
    );
    wheel.setLocalBoundedValue(value);
    sendAxis(value);
  });
  feedback.push(() => {
    if (wheel.isUserActive()) return;
    const value = bounded(state?.args?.[id] ?? 0);
    lastAxis = Number(value.toFixed(4));
    wheel.setState({ value });
    wheelValues.set(id, value);
  });
  cleanup.push(() => {
    live = false;
    wheel.setLocalBoundedValue(0);
    wheelValues.delete(id);
  });
}

/** Release the previous rocker direction before pressing its opposite.
 * @param {HTMLButtonElement} el @param {[string,string]} keys */
function mountStepper(el, keys) {
  el.className = "gp-layered f16-icp-rocker";
  Object.assign(el.dataset, {
    gpType: "rocker",
    gpAxis: "vertical",
    gpState: "center",
  });
  const dir = "/static/shared/assets/f16_icp_rocker/";
  const mark = keys[0] === "dedUp" ? "tri_" : "arrow_";
  el.innerHTML =
    '<img class="gp-layer-bg gp-svg-layer" src="' +
    dir +
    'bg_socket.svg" alt="" draggable="false">' +
    ["up", "down"]
      .map(
        (side, i) =>
          '<span class="gp-half-' +
          (i ? "b" : "a") +
          '">' +
          '<span class="gp-layer-face"></span><span class="gp-layer-content"><span class="gp-layer-markings">' +
          '<img class="gp-svg-layer" draggable="false" alt="" src="' +
          dir +
          mark +
          side +
          '.svg"></span></span></span>',
      )
      .join("");
  let current = "";
  cleanup.push(
    mountDefault(el, (value) => {
      if (current) momentary(current, false);
      current = value === "center" ? "" : keys[value === "up" ? 0 : 1];
      if (current) momentary(current, true);
    }).dispose,
  );
}

/** Map shared four-way switch detents to one ICP pulse per gesture.
 * The spring return only recenters the drawing.
 * @param {HTMLButtonElement} el */
function mountDobber(el) {
  el.dataset.gpType = "switch";
  el.dataset.gpAxis = "4way";
  if (standard) {
    el.classList.add("gp-layered", "standard-dobber");
    const base = "/static/shared/assets/f16_dobber/";
    const image = (/** @type {string} */ file, /** @type {string} */ position = "") => {
      const layer = document.createElement("img");
      layer.className = "gp-svg-layer";
      layer.src = base + file + ".svg";
      layer.alt = "";
      layer.draggable = false;
      if (position) layer.dataset.gpPosition = position;
      else layer.classList.add("gp-layer-bg");
      return layer;
    };
    const shaft = document.createElement("span");
    shaft.className = "gp-layer-dynamic";
    for (const position of ["up", "down", "left", "right", "center"])
      shaft.append(image("shaft-" + position, position));
    el.append(image("base"), shaft);
  }
  const lever = mountDefault(el, (value) => {
    hatDir = value === "left" ? "RTN" : value === "right" ? "SEQ" :
      value === "up" ? "UP" : value === "down" ? "DOWN" : "";
    if (state && hatDir) {
      pulse(hatDir);
      glow = hatDir;
      clearTimeout(timer);
      timer = setTimeout(() => {
        glow = "";
        invalidate();
      }, 145);
    }
    invalidate();
  });
  feedback.push(() => lever.setConnected(!!state?.connected));
  cleanup.push(lever.dispose);
}

/** Local view navigation never issues a DCS command.
 * @param {HTMLButtonElement} el @param {F16Hit} b */
function mountNavigation(el, b) {
  el.dataset.gpCancelOutside = "true";
  let x = 0,
    y = 0;
  mount(el, {
    onPress(_, ev) {
      x = ev.clientX;
      y = ev.clientY;
      if (b.id === "expand") highlight(b.id, true);
    },
    onRelease(_, ev, cancelled) {
      if (b.id === "expand") highlight(b.id, false);
      if (
        cancelled ||
        held.size ||
        controls?.querySelector("[data-gp-dragging]")
      )
        return;
      const scale = canvas.getBoundingClientRect().width / 1200;
      if (b.id === "expand") focusSide = focusSide === "ICP" ? "" : "ICP";
      else if (Math.hypot(ev.clientX - x, ev.clientY - y) >= 24 * scale) return;
      else if (
        lastTap?.id === b.id &&
        ev.timeStamp - lastTap.t < 350 &&
        Math.hypot(x - lastTap.x, y - lastTap.y) < 40 * scale
      )
        focusSide = focusSide ? "" : b.screen ? "R" : "L";
      else {
        lastTap = { id: b.id, x, y, t: ev.timeStamp };
        return;
      }
      lastTap = null;
      invalidate();
    },
  });
}

/** Place a shared control over its original canvas rectangle in panel percentages.
 * @param {F16Hit} b */
function mountZone(b) {
  const el = document.createElement("button");
  el.type = "button";
  el.dataset.gpId = b.id;
  el.dataset.gpType = "button";
  el.setAttribute("aria-label", b.id);
  Object.assign(el.style, {
    left: b.x / 12 + "%",
    top: b.y / 8.34 + "%",
    width: b.w / 12 + "%",
    height: b.h / 8.34 + "%",
  });
  controls?.append(el);
  if (b.cap) keyLayers(el, b);
  if (b.shaft) return mountLever(el, b.shaft);
  if (b.rocker) return mountStepper(el, b.rocker);
  if (b.wheel) return mountWheel(el, b.wheel);
  if (b.pad) return mountDobber(el);
  if (b.screen != null || b.id === "expand") return mountNavigation(el, b);
  cleanup.push(
    mountDefault(el, (value) => {
      const active = value === "down";
      if (b.detent) {
        if (active && state) bindings.get(b.detent[0])?.request(b.detent[1]);
      } else if (b.id === "wing" || b.id === "center") {
        highlight(b.id, active);
        if (active) send(b.id, "press");
      } else momentary(b.id, active);
    }).dispose,
  );
}

/** Apply one telemetry sample silently. Only user requests send commands. */
function receiveControls() {
  for (const update of feedback) update();
}

/** Stop inertia and pending corrections before discarding a view. */
function unmountLayout() {
  for (const dispose of cleanup.splice(0)) dispose();
  feedback.length = 0;
  bindings.clear();
  positions.clear();
  controls?.replaceChildren();
  pressed.clear();
  hatDir = "";
  layout = null;
}

/** Rebuild only when changing views. Telemetry must never disturb pointer capture. */
function mountLayout() {
  if (layout === focusSide) return;
  unmountLayout();
  layout = focusSide;
  for (const b of hit) mountZone(b);
  receiveControls();
}

/** Release held and timed commands on focus loss or session shutdown. */
function releaseAll() {
  unmountLayout();
  for (const id of held) send(id, "release");
  held.clear();
  lastTap = null;
  for (const [id, t] of pulseTimers) {
    clearTimeout(t);
    send(id, "release");
  }
  pulseTimers.clear();
  invalidate();
}
function clearPanel() {
  releaseAll();
  state = null;
  discardFrame("WAITING FOR VIDEO");
}
controls.addEventListener(
  "pointerdown",
  (ev) => {
    if (
      !(ev.target instanceof Element) ||
      !ev.target.closest('[data-gp-id="z0"],[data-gp-id="z1"]')
    )
      lastTap = null;
  },
  true,
);
controls.addEventListener("contextmenu", (ev) => ev.preventDefault());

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
  // Request one frame ahead while preserving metadata and decode order.
  let tail = Promise.resolve();
  stream.onmessage = ({ data }) => {
    tail = tail.then(() => consume(data));
  };
  /** @param {string | Blob} data */
  async function consume(data) {
    try {
      if (videoSocket !== stream || stream.readyState !== WebSocket.OPEN) return;
      if (typeof data === "string" && data.startsWith("insets:")) {
        insets = data.slice(7).split(",").map(Number);
        return;
      }
      clearTimeout(watchdog);
      next();
      if (typeof data === "string") {
        if (data === "unchanged") videoGap=0;
        else if (strip && ["SYNCING INSTRUMENTS","WAITING FOR TEXTURES","CHECK EHSI","CHECK MFD TARGETS"].includes(data)) {
          videoGap ||= performance.now();
          if (performance.now()-videoGap>240) discardFrame(data);
        } else discardFrame(data);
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
        videoGap=0;
        strip = frame;
        if (state) videoAreas.forEach(drawArea);
      }
    } catch {
      stream.close();
    }
  }
  stream.onclose = () => {
    clearTimeout(watchdog);
    if (videoSocket !== stream) return;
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
      if (!data.rwrGeometry && Object.keys(data.rwr || {}).length &&
          data.rwrSource!=="restricted") missingSince ||= performance.now();
      else missingSince=0;
      state = data;
      receiveControls();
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
const appearance = setupAppearance(applyStyle, releaseAll);
applyStyle(initialStyle());
connect();
connectVideo();
