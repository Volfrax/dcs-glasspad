/**
 * F-16C frontend contracts. Wire shapes mirror aircraft/f16c/lua/f16c.lua and
 * aircraft/f16c/module.py; panel.js owns the canvas renderer and input model.
 */

/** Logical cockpit arguments read by the F-16C Lua module. Missing reads are omitted or null. */
interface F16Args {
  sym?: number | null;
  brt?: number | null;
  depr?: number | null;
  cont?: number | null;
  gain?: number | null;
  drift?: number | null;
  roll?: number | null;
  pitch?: number | null;
  master?: number | null;
  laser?: number | null;
  selector?: number | null;
  left?: number | null;
  right?: number | null;
  ten?: number | null;
  one?: number | null;
  hundreds?: number | null;
}

/** One raw DED indication entry as emitted by list_indication(). */
interface F16DedEntry {
  name: string;
  val: string;
}

/** A positioned DED cell: column, row, text, inverse video. */
type F16DedCell = [column: number, row: number, text: string, inverse: boolean];

/** One RWR bearing; power, code and signal are optional in the Lua payload. */
interface F16RwrContact {
  az: number;
  code?: string | null;
  power?: number | null;
  signal?: string | null;
}

/** Where the current RWR contact list came from. */
type F16RwrSource = "tws" | "params" | "empty" | "unavailable";

/**
 * Selected-seat telemetry payload delivered on /aircraft/f16c/ws.
 * Lua encodes empty tables as objects, so rwr and ded are arrays or empty objects.
 */
interface F16State {
  type: "f16c";
  connected: boolean;
  module?: string;
  channel?: string;
  aircraft?: string;
  native_strip?: boolean;
  args?: F16Args;
  ded?: F16DedEntry[] | Record<string, never>;
  grid?: F16DedCell[];
  rwr?: string[] | Record<string, never>;
  rwrMode?: string;
  rwrSource?: F16RwrSource;
  contacts?: F16RwrContact[] | null;
}

/** The three pre-baked texture slots used by rect(), circ() and key(). */
type F16PaintKey = "panel" | "key" | "round";

/** A solid colour or one of the cached canvas paint swatches. */
type F16PaintSource = string | HTMLCanvasElement;

/** Painted texture slots; solid colours until coat() replaces them with canvas swatches. */
type F16Paint = Record<F16PaintKey, F16PaintSource>;

/** Optional cap styling accepted by key(). */
interface F16KeyOptions {
  on?: boolean;
  circle?: boolean;
  font?: number;
  r?: number;
  px?: number;
  py?: number;
  grip?: boolean;
}

/** Extra hit-target metadata spread into the rectangle recorded by zone(). */
interface F16ZoneOptions {
  sw?: number;
  idx?: number;
  pad?: boolean;
  lever?: string[];
  wheel?: import("./panel.js").ThumbWheel;
  screen?: number;
}

/** One screen-space hit rectangle recorded by zone() and matched by lookup(). */
interface F16Hit extends F16ZoneOptions {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Direction reported by the ICP dobber pad. */
type F16PadDir = "UP" | "DOWN" | "RTN" | "SEQ" | "";

/** A hit target currently owned by one pointer. */
interface F16Contact extends F16Hit {
  p: [number, number];
  releaseButton?: (cancelled: boolean) => void;
  value?: number | null;
  latched?: number;
  cx?: number;
  cy?: number;
  dir?: F16PadDir;
  relative?: boolean;
  lock?: F16PadDir;
}

/** A pending switch selection cleared after telemetry confirms it or after timeout. */
interface F16SwitchRequest {
  index: number;
  failed: boolean;
}

/** Last tap used for double-tap MFD focus. */
interface F16LastTap {
  id: string;
  x: number;
  y: number;
  t: number;
}

/** One transformed instrument rectangle that receives viewport video frames. */
interface F16VideoArea {
  idx: number;
  x: number;
  y: number;
  size: number;
  bleed: number;
  matrix: DOMMatrix;
}

/** Logical IDs for the four ICP thumbwheels; each maps to a numeric DCS argument. */
type F16WheelId = "sym" | "brt" | "depr" | "cont";

/** Control-plane socket returned by the shared client. */
type F16Socket = ReturnType<Window["GlassPad"]["createSocket"]>;
