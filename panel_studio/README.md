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

## Loading Your Own Aircraft Controls (Studio Packs)

Panel Studio is a pure shell. Both the built-in examples (`aircraft/_examples/`) and real aircraft modules use the exact same **Studio Pack** format and folder layout — you never need to edit `panel_studio/` HTML, CSS, or JavaScript.

Create an optional `studio/` folder inside your aircraft module (copy `aircraft/_examples/` as a reference):

```text
aircraft/<id>/
├── frontend/             # Real aircraft skins, SVGs, CSS (served at /aircraft/<id>/static/)
│   ├── assets/
│   └── skins/
└── studio/               # Developer-only Studio Pack (excluded from release builds by build.py)
    ├── pack.json         # Manifest declaring stylesheets & specimens
    └── specimens.html    # <template id="..."> markup snippets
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
  "templates": "./specimens.html",
  "backdrop": { "color": "#464741", "texture": true },
  "specimens": [
    {
      "id": "warn_btn",
      "type": "button",
      "role": "hero",
      "title": "Master Warning",
      "tabLabel": "Warning",
      "hint": "Press and hold to test cap travel and illumination.",
      "template": "tpl-warn-btn",
      "aspect": "160 / 100",
      "defaultSize": 168
    }
  ]
}
```

### Supported Specimen Fields

| Field | Required | Description |
| --- | --- | --- |
| `kind` | No | Pack grouping in the dropdown: `"aircraft"` (default) or `"example"` (sorted first under **Examples**). |
| `id` | Yes | Unique specimen ID within the pack. |
| `type` | Yes | One of `button`, `rocker`, `switch`, `selector`, `lamp`, `screen`, `fixed_display`. |
| `role` | No | `"hero"` (default) or `"context"` (shown via the **CONTEXT** button). |
| `title` | Yes | Heading shown above the stage. |
| `tabLabel` | No | Short label when multiple hero specimens share a tab. |
| `hint` | No | Helper text below the stage heading. |
| `template` | Yes | ID of a `<template id="...">` inside the `templates` HTML file. |
| `downOverrideTemplate` | No | Optional `<template>` ID for a button's stationary `.gp-layer-down` override. |
| `aspect` | No | CSS ratio string such as `"1 / 1"`, `"46 / 100"`, or `"160 / 100"`. |
| `sizing` | No | `"box"` (default, uses `aspect` + size slider) or `"fill"` (fills stage). |
| `defaultSize` | No | Initial slider size in CSS pixels. |
| `stylesheets` | No | Extra CSS URLs loaded only when this specimen is active. |
| `backdrop` | No | Optional `{ "color": "#...", "texture": true/false }` override. |
| `modes` | No | For `screen` specimens: list of `data-demo` mode tabs (e.g. `["media", "html", "hybrid"]`). |

### Reloading & Deep Links

- Tap **↻** to reload Panel Studio, including shared scripts, styles and packs. This also works from the iPad Home Screen. The selected pack, primitive and specimen stay selected. Unsaved slider changes reset.
- URL query parameters keep your view bookmarkable: `?pack=<id>&prim=<type>&specimen=<id>`.
- See [aircraft/_examples/studio/pack.json](../aircraft/_examples/studio/pack.json) and [aircraft/_examples/studio/specimens.html](../aircraft/_examples/studio/specimens.html) for a complete working reference.
