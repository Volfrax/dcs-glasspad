# Panel Studio

Start the local server for desktop and tablet previews. Panel Studio uses browser modules and discovers Studio Packs dynamically, so opening the HTML file directly from disk will not work.

From the repository root, activate your Python virtual environment or conda environment, then run:

```sh
python -m pip install -r requirements.txt
python panel_studio/serve_studio.py
```

Optional flags: `--host 0.0.0.0` and `--port 8130` (default).

- On the computer, open [Panel Studio](http://localhost:8130/).
- Try the [feedback examples](http://localhost:8130/feedback.html) to compare button, switch, and wheel behavior.
- On a tablet, open `http://<computer-LAN-IP>:8130/`. On iPad, use Safari's **Share → Add to Home Screen** for a standalone window.

Keep the server running while testing. Press **Ctrl+C** in the terminal to stop it. Panel Studio shares port 8130 with GlassPad by default, so run only one at a time or pass `--port`.

---

## How Panel Studio Works

Panel Studio models GlassPad's 3-layer frontend hierarchy:

1. **Primitives** (`[data-gp-type="..."]`) — individual controls and readouts (`button`, `rocker`, `switch`, `selector`, `encoder`, `lamp`, `screen`, `fixed_display`, etc.).
2. **Panels** (`.gp-panel`) — self-contained, fixed-aspect-ratio hardware units that scale uniformly via container-relative units (`cqw`, `cqh`, `cqmin`, `%`).
3. **Page Layout** — one or more panels arranged together for a tablet screen.

The top bar has only **two selections**: **which pack/aircraft** (`#pack-select`) and **which panel** (`#panel-tabs`). Every `[data-gp-type]` primitive on the loaded panel auto-mounts with the author's real CSS **untouched**, and whichever primitive you touch last becomes active in the right-hand **Inspector** (including output primitives like `lamp` and `fixed_display`, via click hit-testing or the **Selected Control** dropdown).

Use the viewport aspect selector (`Fit`, `iPad 4:3`, `Tablet 16:10`, `16:9`, `Portrait 3:4`) and **Panel scale** slider to verify uniform scaling across screen shapes.

---

## Loading Your Own Aircraft Panels (Studio Packs)

Panel Studio is a pure shell. Both the built-in examples (`aircraft/_examples/`) and real aircraft modules use the exact same **Studio Pack** format and folder layout — you never need to edit `panel_studio/` HTML, CSS, or JavaScript.

Create an optional `studio/` folder inside your aircraft module (copy `aircraft/_examples/` as a reference):

```text
aircraft/<id>/
├── frontend/             # Real aircraft skins, SVGs, CSS (served at /aircraft/<id>/static/)
│   ├── assets/
│   └── skins/
└── studio/               # Developer-only Studio Pack (excluded from release builds by build.py)
    ├── pack.json         # Manifest declaring stylesheets & panels
    └── panels.html       # <template id="..."> panel markup snippets
```

> Folders under `aircraft/` that start with `_` (like `_examples`) or lack an `__init__.py` are automatically ignored by GlassPad's runtime registry and `build.py`, so template/example packs never appear in the live server or release `.exe`.

Panel Studio exposes the exact same URLs as GlassPad (`/static/...`, `/aircraft/<id>/static/...`) plus `/aircraft/<id>/studio/...` for your pack files. Each pack renders inside an isolated `<iframe>` stage (`stage.html`), so your real aircraft CSS can safely style `:root`, `body`, or layout classes without colliding with the Studio toolbar.

### Minimal `pack.json`

```json
{
  "name": "My Aircraft",
  "stylesheets": [
    "/aircraft/my_id/static/skins/buttons.css"
  ],
  "templates": "./panels.html",
  "backdrop": { "color": "#464741", "texture": true },
  "panels": [
    {
      "id": "ufc",
      "tabLabel": "UFC",
      "title": "Up-Front Controller",
      "hint": "Click any control to inspect its CSS tokens.",
      "template": "tpl-panel-ufc",
      "aspect": "16 / 10"
    }
  ]
}
```

### Supported Panel Fields

| Field | Required | Description |
| --- | --- | --- |
| `id` | Yes | Unique panel ID within the pack. |
| `tabLabel` | No | Short top-bar tab label (defaults to `title`). |
| `title` | Yes | Heading shown above the stage. |
| `hint` | No | Helper text beside the stage heading. |
| `template` | Yes | ID of a `<template id="...">` inside the `templates` HTML file. |
| `aspect` | No | Fixed panel aspect ratio such as `"16 / 10"` or `"4 / 3"`. |
| `sizing` | No | `"panel"` (default when `aspect` is set; scales uniformly inside the viewport) or `"fill"` (fills stage for multi-panel page compositions). |
| `stylesheets` | No | Extra CSS URLs loaded only when this panel is active. |
| `backdrop` | No | Optional `{ "color": "#...", "texture": true/false }` override. |
| `downOverrides` | No | Optional map of `{ "<data-gp-id>": "<template-id>" }` for testing button `.gp-layer-down` SVGs. |
| `screenModes` | No | Optional map of `{ "<data-gp-id>": ["media", "html", "hybrid"] }` for `screen` `data-demo` tabs. |

### Non-Destructive Inspector & Deep Links

- Sliders read the control's computed CSS (`getComputedStyle`) when selected and only write inline overrides when you adjust them.
- **Reset to skin** clears inline overrides and restores the original `data-*` attributes from your template.
- **Copy CSS** copies only the custom properties you overrode, ready to paste into your stylesheet.
- For [encoders](../docs/UI_PRIMITIVE_VISUALS.md#encoder-feedback), the inspector groups artwork under Background, Dynamic and Overlay. All moving parts share the Dynamic switch. Layer visibility and bounds are preview settings. No inspector script is needed in the pack.
- Tap **↻** to reload Panel Studio (including shared scripts, styles, and packs).
- URL query parameters preserve your view: `?pack=<id>&panel=<panel-id>&control=<data-gp-id>`.
- See [aircraft/_examples/studio/pack.json](../aircraft/_examples/studio/pack.json) and [aircraft/_examples/studio/panels.html](../aircraft/_examples/studio/panels.html) for a complete working reference.
