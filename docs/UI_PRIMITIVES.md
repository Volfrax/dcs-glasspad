# GlassPad panel export contract

A panel is ordinary HTML with an aircraft stylesheet and an aircraft script. The tablet needs no editor runtime. Load these assets in order, then run the aircraft script after the panel markup exists.

```html
<link rel="stylesheet" href="/static/shared/base.css">
<link rel="stylesheet" href="/static/shared/controls.css">
<link rel="stylesheet" href="./skin.css">
<section class="panel">
  <button type="button" data-gp-type="button" data-gp-id="test">TEST</button>
  <div data-gp-type="selector" data-gp-id="range" data-gp-count="3"
       data-gp-variant="linear" data-gp-axis="vertical">
    <button type="button" data-gp-index="0">LOW</button>
    <button type="button" data-gp-index="1">MID</button>
    <button type="button" data-gp-index="2">HIGH</button>
    <i class="pointer"></i>
  </div>
</section>
<script src="/static/shared/client.js"></script>
<script src="/static/shared/controls.js"></script>
```

Use aircraft static URLs for skin assets when serving through GlassPad. Export each panel in a relatively positioned box with its own fixed CSS `aspect-ratio: W / H`. Size the box to fit the available space. For a design rectangle (x, y, w, h), emit absolute left, top, width and height as percentages of W, H, W and H respectively. Use border-box sizing. Keep the hit surface axis-aligned and rotate or translate artwork inside it. Drag distances use displayed CSS pixels.

## Ownership and mounting

Every root has exactly one case-sensitive `data-gp-type` below and one nonempty `data-gp-id` unique in the document. IDs are opaque strings. HTML `id`, classes, child tags, artwork, ARIA labels and aircraft command mappings belong to the author. Use native buttons with `type="button"` where appropriate. Do not nest input roots. Screens may contain other controls. Leave the child structure of a fixed display empty or text-only.

Call `window.GlassPad.controls.mount(element, handlers = {})` exactly once per root after inserting its children. No automatic scanning or event delegation occurs. Keep the returned handle for the lifetime of the panel. It has `el` and `setState(patch)`. The existing socket, stream and momentary helpers remain available. Do not bind two input helpers to one element.

The shared [control declarations](../frontend/shared/glasspad.d.ts) describe callback arguments and mounted handles. When changing the API, update the declarations, JSDoc and this contract together. Run the [frontend type check](DEVELOPMENT.md#frontend-type-checking) on hand-written and exported panel scripts.

```js
const controls = window.GlassPad.controls;
const root = document.querySelector('[data-gp-id="test"]');
if (!controls || !(root instanceof HTMLElement)) {
  throw new Error("Load controls.js and the TEST button before mounting");
}
const test = controls.mount(root, {
  onPress: () => test.setState({state: "down"}),
  onRelease: () => test.setState({state: "up"}),
});
test.setState({state: "up", lit: false});
// On the next telemetry frame, updating the light leaves the contact alone.
test.setState({lit: 0.65});
```

Rendering is synchronous and silent. Omitted fields retain their previous values. Initialize visual state in the aircraft script. Configuration is static. Use finite decimal numbers without units and lowercase literal `true` or `false` for Boolean attributes. Leave runtime attributes to the library except when supplying a matching initial skin state. The module owns spring return, toggling, magnetic trips, command timing, wrap and reconciliation.

## Rendering

| Type | Fields passed to setState | Skin hooks |
|---|---|---|
| `button` | `state` up or down, optional `lit` | Contact and lamp are independent |
| `rocker` | `state` center, up, down or horizontal left, right | Contact |
| `switch_2`, `switch_3` | `state` up/down or left/right, plus center for three positions | Contact |
| `hat_4` | `state` center, up, down, left, right or push | Contact |
| `selector` | Integer `index` from 0 through count − 1, or −1 to clear | Selection, position and angle |
| `scroll_wheel` | `offset` in pixels, plus `value` when bounded | `--gp-offset` in px |
| `continuous_dial` | `angle` in degrees for relative motion, `value` for bounded motion | `--gp-angle` in deg |
| `lamp` | Optional named `state` and independent `lit` | Contact and lamp hooks for text, SVG or textures |
| `fixed_display` | `text` string or number | One stable Text node |
| `screen` | Optional named `state` | Contact hook on the container, children untouched |
| `gauge_radial` | `value` clamped to 0…1 | `--gp-value` and `--gp-angle` |
| `gauge_linear` | `value` clamped to 0…1 | Unitless `--gp-value` |
| `static_artwork` | No required state, optional named `state` | Passive artwork, labels or faceplate |

- The contact hook is `data-gp-state` on the root, exactly the supplied string. Lamp intensity accepts a Boolean or 0…1, clamps to that interval, sets unitless `--gp-lit` and writes `data-gp-lit="true"` above zero or `"false"` at zero. Match the value explicitly.
- `fixed_display` requires `data-gp-length`, a positive integer capacity in Unicode code points. The first N characters are retained. Format signs, zeros, spacing and decimal points in aircraft code. Reserve the physical width in the skin. Short text stays short. Mount creates one text node and later updates only change its data when needed.
- For `screen`, mount the wrapper. Pass its canvas directly to `GlassPad.createLiveStream` or update SVG and text children in aircraft code. Outputs register no input handlers. The screen allows child hit testing. Other outputs and artwork are pointer-transparent.
- Angles use CSS degrees. `data-gp-start` defaults to 0 and `data-gp-sweep` to 360. Radial gauges and bounded dials use start + normalized fraction × sweep. A negative sweep reverses these instruments.

```css
/* Example skin bindings. The aircraft specifies dimensions and transform origins. */
[data-gp-id="test"][data-gp-state="down"] { transform: translateY(1px); }
[data-gp-id="range"] .pointer { position: absolute; top: var(--gp-pos); }
[data-gp-type="gauge_radial"] .needle { transform: rotate(var(--gp-angle)); }
[data-gp-type="gauge_linear"] .fill { transform: scaleX(var(--gp-value)); }
[data-gp-type="lamp"] .lens { opacity: var(--gp-lit, 0); }
```

## Contacts and selectors

All handlers are optional. A primary mouse button, pen or finger captures the root. Different roots work simultaneously. Extra pointers on a busy root are ignored. During contact the root has `data-gp-dragging="true"`, removed on release. For these controls `data-gp-cancel-outside="true"` releases immediately on leaving the rectangle. The default keeps capture until lift. A pointer cancellation or lost capture always ends the contact. Cancellation does not undo earlier callbacks.

- `onPress(position, event)` runs at pointer down. `onRelease(position, event, cancelled)` runs once at the end with the last sampled position. Use the cancellation flag for release-to-commit behavior. Always release held simulator keys.
- A button reports `down` as the contact. A rocker reports the initial half, then `onSelect(position, event)` when the finger changes halves. `data-gp-axis` defaults to `vertical` (up to down). Use `horizontal` for left to right. Center is the aircraft's optional rest position.
- Switches use the same axis. Taps target halves or equal thirds. `onSelect(position, event, swipe)` runs before a successful release. Travel of at least 8 CSS pixels along the axis marks a swipe. Final displacement of at least 8 pixels selects its direction, otherwise the final zone wins. For keyboard activation of a native switch button the arguments are `null, clickEvent, false`. The aircraft decides what a tap means.
- Hats and selectors fire `onSelect(position, event)` immediately after press and on changes. The hat takes the dominant axis measured in fractions of the surface. The central radius of 0.2 reports `center`, or `push` with `data-gp-push="true"`. Defer push to release if a center drag should suppress it.
- A selector requires `data-gp-count` ≥ 2. Use `data-gp-variant="linear"` (default) or `"circular"`. Position is a zero-based integer. Optional descendants with `data-gp-index="0"` through N − 1 override geometry where hit. A keyboard click on a detent reports its index through `onSelect`.
- Linear hit testing divides the axis into N equal bands. `--gp-pos` is the center percentage (index + 0.5) × 100 / N. Circular hit testing uses the nearest angle clockwise from twelve o'clock in normalized coordinates. Set start and a positive sweep ≤ 360. A full circle has N intervals, a partial arc has N − 1 and clamps to the nearer endpoint outside the arc. `--gp-angle` includes the start angle.
- Selection writes `data-gp-selected` on the root and `data-gp-active="true"` or `"false"` on indexed children. Index −1 clears highlights and leaves the previous position and angle in place. Use a CSS fallback before the first selection.

## Wheel and dial engine

Both types use the same axis drag, flick, mouse notch and batching implementation. Dragging up or right increases the logical value. A wheel event uses the dominant delta axis, one step per event, with positive delta equivalent to dragging down or right. Touching a moving control brakes it. Capture continues outside the track. Cancellation ends motion without launching a flick.

| Attribute | Default | Meaning |
|---|---|---|
| `data-gp-axis` | vertical | vertical or horizontal |
| `data-gp-mode` | discrete | discrete, float or bounded |
| `data-gp-invert` | false | Reverse logical direction |
| `data-gp-step` | 18 | Positive CSS pixels per step |
| `data-gp-scale` | 0.1 | Float delta per step |
| `data-gp-min`, `data-gp-max` | −1, 1 | Increasing bounded limits |
| `data-gp-travel` | 0 | Pixels across bounded range, zero uses max(220, twice the width) |
| `data-gp-detent` | 0 | Bounded snap radius around zero in value units |
| `data-gp-period` | 0 | Drum texture repeat in pixels, zero leaves offset unwrapped |
| `data-gp-degrees` | 1 | Signed nonzero degrees per physical pixel for relative dials |
| `data-gp-flush` | 40 | Minimum milliseconds between batches during motion |
| `data-gp-settle` | 300 | Milliseconds to remain busy after motion ends |

Physical displacement increases down or right independently of logical inversion. Relative dials preserve accumulated rotation. Bounded controls also publish the raw `--gp-value` and normalized `--gp-pos` percentage. The bounded drum texture follows physical movement while its marker follows the value.

- `onDelta(payload)` receives `{count}` for discrete signed whole steps, `{delta}` for relative float movement or `{value}` for an absolute bounded position. Float and bounded reports use four decimal places of precision. Final motion flushes immediately. Bounded mode also reports the final position on lift or coast end.
- `isAtSoftLimit(direction)` returns true to block a logical direction (+1 or −1) and brake. The module derives this from its own limits or telemetry.
- `onLocalValue(value)` reports bounded changes immediately for linked displays. `onInteractStart()` signals contact or a mouse notch. `onInteractStop()` signals the end of interaction including coasting.
- `handle.isMoving()` covers drag and inertia. `handle.isUserActive()` also covers pending flushes and settling. Check it before applying delayed telemetry when local motion should take precedence. `setState` itself never waits.
- `handle.setLocalBoundedValue(value)` brakes, flushes prior movement, clamps and paints a local position, calls `onLocalValue` and starts settling. The module sends any corresponding reset command.

