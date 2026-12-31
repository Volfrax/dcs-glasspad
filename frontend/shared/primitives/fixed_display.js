/**
 * Format decimal digits before laying them out. Rounding the decimal spelling
 * avoids binary floating-point surprises at boundaries such as 9.995.
 * @param {string} raw Signed number or numeric string.
 * @param {number | "auto"} precision Fraction digits to display.
 * @returns {{negative: boolean, whole: string, fraction: string} | null} Magnitude and sign, or no numeric value.
 */
function decimalParts(raw, precision) {
  const match = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(raw);
  if (!match || (!match[2] && !match[3])) return null;
  const [, sign, integer, fraction = "", exponent = "0"] = match;
  const shift = Number(exponent);
  // Bound exponent expansion to the range used by finite JavaScript numbers.
  if (!Number.isFinite(Number(raw)) || shift < -324 || shift > 308) return null;
  const point = integer.length + shift;
  let digits = integer + fraction;
  const places = precision === "auto" ? Math.max(0, digits.length - point) : precision;
  const cut = point + places;
  const roundUp = digits[cut] >= "5";
  digits = digits.slice(0, Math.max(0, cut)).padEnd(cut, "0").padStart(places + 1, "0");
  if (roundUp) {
    // Carry across the decimal boundary before counting cells for overflow.
    let i = digits.length - 1;
    while (i >= 0 && digits[i] === "9") i--;
    digits = digits.slice(0, Math.max(0, i)) + (i < 0 ? "1" : String(Number(digits[i]) + 1))
      + "0".repeat(digits.length - i - 1);
  }
  const split = digits.length - places;
  return {
    negative: sign === "-" && /[1-9]/.test(digits),
    whole: digits.slice(0, split).replace(/^0+(?=\d)/, ""),
    fraction: digits.slice(split),
  };
}

/**
 * Allocate the glyph and boundary marker once. A hidden marker takes no space.
 * @returns Stable elements for a single character position.
 */
function createCell() {
  const cell = document.createElement("span");
  const glyph = document.createElement("span");
  const decimal = document.createElement("span");
  cell.className = "gp-cell";
  glyph.className = "gp-glyph";
  decimal.className = "gp-decimal";
  decimal.hidden = true;
  cell.append(glyph, decimal);
  return {cell, glyph, decimal};
}

/**
 * Mount a plain text readout or a layered row of fixed character positions.
 * @param {HTMLElement} el Readout with data-gp-length and optional formatting attributes.
 * @returns {(value: string | number) => void} Update the readout without dispatching input.
 */
export function fixedDisplay(el) {
  const d = el.dataset;
  const length = Number(d.gpLength);
  if (!Number.isSafeInteger(length) || length < 1) throw new RangeError("Invalid display length");
  if (!el.classList.contains("gp-layered")) {
    const node = document.createTextNode(el.textContent);
    el.replaceChildren(node);
    return value => {
      const next = Array.from(String(value)).slice(0, length).join("");
      if (node.data !== next) node.data = next;
    };
  }

  const numeric = d.gpFormat === "number";
  const align = d.gpAlign ?? (numeric ? "right" : "left");
  const mode = d.gpDecimalMode ?? "cell";
  const precision = d.gpDecimals === "auto" ? "auto" : Number(d.gpDecimals ?? 0);
  if (precision !== "auto" && (!Number.isSafeInteger(precision) || precision < 0 || precision > 100)) {
    throw new RangeError("Expected 0 to 100 decimal places or auto");
  }

  // Only the content layer belongs to this renderer. Keep the skin and its overlay intact.
  const labels = Array.from(el.childNodes).filter(node => node.nodeType === Node.TEXT_NODE);
  const initial = labels.map(node => node.textContent).join("").trim();
  for (const node of labels) node.remove();
  const content = el.querySelector(":scope > .gp-layer-content") ?? document.createElement("span");
  content.classList.add("gp-layer-content");
  const cells = Array.from({length}, createCell);
  content.replaceChildren(...cells.map(item => item.cell));
  if (!content.parentNode) el.insertBefore(content, el.querySelector(":scope > .gp-layer-overlay"));
  el.style.setProperty("--gp-count", String(length));

  /** @param {string | number} value Text, numeric input or an unavailable marker such as "---". */
  function update(value) {
    const raw = String(value);
    const number = numeric ? decimalParts(raw.trim(), precision) : null;
    let text = raw;
    let dot = -1;
    if (number) {
      const sign = number.negative ? "-" : d.gpSign === "always" ? "+" : d.gpSign === "reserved" ? " " : "";
      const separator = number.fraction && mode === "cell" ? "." : "";
      const suffix = separator + number.fraction;
      const whole = d.gpPad === "zero"
        ? number.whole.padStart(length - sign.length - suffix.length, "0")
        : number.whole;
      text = sign + whole + suffix;
      if (number.fraction && mode === "between") dot = sign.length + whole.length - 1;
    }

    const characters = Array.from(text);
    const excess = characters.length - length;
    if (excess > 0) {
      if (d.gpOverflow !== "true") d.gpOverflow = "true";
    } else if (d.gpOverflow !== undefined) delete d.gpOverflow;

    // The same shift keeps a decimal attached to its digit through alignment and clipping.
    const offset = excess > 0 ? (numeric ? -excess : 0)
      : align === "right" ? -excess : align === "center" ? Math.floor(-excess / 2) : 0;
    for (let i = 0; i < length; i++) {
      const {glyph, decimal} = cells[i];
      const index = i - offset;
      const char = characters[index];
      const next = !char || char === " " ? "" : char;
      if (glyph.textContent !== next) glyph.textContent = next;
      const hidden = dot < 0 || index !== dot;
      if (decimal.hidden !== hidden) decimal.hidden = hidden;
    }
  }
  if (initial) update(initial);
  return update;
}
